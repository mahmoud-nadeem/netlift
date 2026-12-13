"""Copy the champion–challenger table and the locked test result into the website's evidence file.

The website's Model evidence page reads ``src/netlift/web/static/evidence.json``. This
script writes it from ``reports/t57-champion-challenger.json`` (validation, T77) and
``reports/t70/locked-test-result.json`` (the locked test split, opened once in T70), so
the page's numbers are copied by script, never by hand. The file holds aggregate metrics
only: no rows, scores or outcomes.

Example:
    python scripts/build_web_evidence.py
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Any

from netlift.utils.errors import ContractError
from netlift.utils.tracking import file_sha256

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports" / "t57-champion-challenger.json"
LOCKED = ROOT / "reports" / "t70" / "locked-test-result.json"
PROFIT_CURRENCY = "USD"  # config/t70.yaml states the profit example's inputs in USD
OUT = ROOT / "src" / "netlift" / "web" / "static" / "evidence.json"
FIELDS = ("value", "ci_low", "ci_high")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Read the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--report", type=Path, default=REPORT)
    parser.add_argument("--locked", type=Path, default=LOCKED)
    parser.add_argument("--out", type=Path, default=OUT)
    return parser.parse_args(argv)


def evidence(report: dict[str, Any], source: str, source_sha256: str) -> dict[str, Any]:
    """The page's view of the table: point values and intervals, and where they came from."""
    if "metrics" not in report or "differences_vs_forest" not in report:
        raise ContractError("The report has no metrics or no paired differences.")

    def trim(block: dict[str, Any]) -> dict[str, Any]:
        return {
            model: {
                metric: {field: values[field] for field in FIELDS}
                for metric, values in metrics.items()
            }
            for model, metrics in block.items()
        }

    any_metric = next(iter(next(iter(report["metrics"].values())).values()))
    return {
        "source": source,
        "source_sha256": source_sha256,
        "split": any_metric["split_name"],
        "library": f"{any_metric['library']} {any_metric['library_version']}",
        "bootstrap": report.get("bootstrap"),
        "provenance": report.get("provenance"),
        "metrics": trim(report["metrics"]),
        "differences_vs_forest": trim(report["differences_vs_forest"]),
    }


def interval(pair: dict[str, Any]) -> dict[str, float]:
    """A ``{value, ci: [low, high]}`` entry as ``{value, ci_low, ci_high}``."""
    low, high = pair["ci"]
    return {"value": pair["value"], "ci_low": low, "ci_high": high}


def triple(values: list[float]) -> dict[str, float]:
    """A ``[value, low, high]`` list as ``{value, ci_low, ci_high}``."""
    value, low, high = values
    return {"value": value, "ci_low": low, "ci_high": high}


def locked_test(
    result: dict[str, Any], source: str, source_sha256: str
) -> dict[str, Any]:
    """The page's view of the locked test result: the registered checks, deciles and profit rule."""
    missing = {
        "K1",
        "K2",
        "metrics",
        "challenger_minus_champion",
        "deciles",
        "profit_example",
    }
    missing -= set(result)
    if missing or result.get("split") != "test":
        raise ContractError(
            f"Not a locked test result: missing {sorted(missing)} or split is not test."
        )

    def metrics(block: dict[str, Any]) -> dict[str, Any]:
        return {
            "qini": {f: block["qini"][f] for f in FIELDS},
            "auuc": {f: block["auuc"][f] for f in FIELDS},
            **{
                f"uplift_at_{round(float(k) * 100)}": {f: v[f] for f in FIELDS}
                for k, v in block["uplift_at_k"].items()
            },
        }

    def k1(block: dict[str, Any]) -> dict[str, Any]:
        return {
            "k": block["k"],
            "contacts": block["contacts"],
            "difference": interval(block["difference"]),
            "verdict": block["verdict"],
        }

    deciles = []
    for val, test in zip(
        result["deciles"]["validation_table"],
        result["deciles"]["measured_on_test"],
        strict=True,
    ):
        if val["decile"] != test["decile"]:
            raise ContractError(
                "The validation and test decile tables are not in the same order."
            )
        deciles.append(
            {
                "decile": val["decile"],
                "validation": {
                    "value": val["uplift"],
                    "ci_low": val["ci_low"],
                    "ci_high": val["ci_high"],
                },
                "test": {
                    "value": test["uplift"],
                    "ci_low": test["ci_low"],
                    "ci_high": test["ci_high"],
                },
                "validation_inside_test_interval": bool(
                    test["ci_low"] <= val["uplift"] <= test["ci_high"]
                ),
            }
        )

    profit = result["profit_example"]
    scenarios = []
    for name, scenario in profit["scenarios"].items():
        policies = scenario["policies"]
        scenarios.append(
            {
                "impressions_per_contact": int(name.split("_")[0]),
                "cost_per_contact": scenario["cost_per_contact"],
                "contacts": {
                    p: policies[p]["contacts"]
                    for p in ("champion_profit_max", "response_top_k")
                },
                "champion_profit_max_minus_response_top_k": triple(
                    scenario["paired_differences"][
                        "champion_profit_max_minus_response_top_k"
                    ]
                ),
            }
        )
    scenarios.sort(key=lambda s: s["impressions_per_contact"])
    settings = result["settings"]
    return {
        "source": source,
        "source_sha256": source_sha256,
        "split": result["split"],
        "rows": result["rows"],
        "bootstrap": {
            "n_resamples": settings["n_resamples"],
            "seed": settings["seed"],
            "confidence_level": settings["confidence_level"],
        },
        "metrics": {
            model: metrics(block) for model, block in result["metrics"].items()
        },
        "response_minus_champion_qini": {
            f: result["challenger_minus_champion"]["response_model"]["qini"][f]
            for f in FIELDS
        },
        "K1": k1(result["K1"]),
        "K1_other_k": [k1(b) for b in result.get("sensitivity", {}).get("other_k", [])],
        "K2": {
            "qini": {f: result["K2"]["qini"][f] for f in FIELDS},
            "auuc": {f: result["K2"]["auuc"][f] for f in FIELDS},
            "met": result["K2"]["met"],
        },
        "deciles": deciles,
        "profit": {
            "currency": PROFIT_CURRENCY,
            "k": profit["k"],
            "margin_per_conversion": profit["margin_per_conversion"],
            "scenarios": scenarios,
        },
    }


def main(argv: list[str] | None = None) -> None:
    """Write the evidence file."""
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    args = parse_args(argv)
    report = json.loads(args.report.read_text(encoding="utf-8"))
    data = evidence(
        report, "reports/t57-champion-challenger.json", file_sha256(args.report)
    )
    result = json.loads(args.locked.read_text(encoding="utf-8"))
    data["locked_test"] = locked_test(
        result, "reports/t70/locked-test-result.json", file_sha256(args.locked)
    )
    args.out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    logger.info("wrote %s from %s and %s", args.out, args.report, args.locked)


if __name__ == "__main__":
    main()
