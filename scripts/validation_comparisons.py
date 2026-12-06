"""The X-learner against the response model, and the profit example, on validation.

Report section 7 quotes these numbers. They use the champion–challenger table's saved
per-resample results (``scripts/champion_challenger_table.py``), so every comparison is
paired on the table's within-arm resamples (1,000, seed 42), and the score files are
checked against the SHA-256 values the table recorded. T70 computes the same quantities
on the test split (ADR 0010).

- The X-learner minus the response model on Qini, AUUC and uplift@10/20/30%, paired.
- The same at k = 0.2 in incremental conversions, as K1 is reported.
- Spearman's rank correlation between the two models' validation scores.
- The profit example (``config/t70.yaml``, ``netlift.decision.profit``).

Outputs ``reports/validation-comparisons.json`` and ``.md``.

Example:
    python scripts/validation_comparisons.py
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml
from scipy.stats import spearmanr

from netlift.decision.config import load_decision_settings
from netlift.decision.deciles import DecileTable
from netlift.decision.profit import ProfitExample, profit_comparison
from netlift.evaluation.contracts import MetricResult, paired_difference
from netlift.evaluation.conversions import k1_conversions
from netlift.utils.errors import ContractError
from netlift.utils.tracking import file_sha256, git_commit, git_dirty

sys.path.insert(0, str(Path(__file__).resolve().parent))
import champion_challenger_table as table_script

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]
PROCESSED = ROOT / "data" / "processed"
METRICS = ("qini", "auuc", "uplift_at_10", "uplift_at_20", "uplift_at_30")
CHAMPION = "uplift_forest"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Command-line arguments; the defaults are the table's own inputs."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--results",
        type=Path,
        default=PROCESSED / "t57-champion-challenger-results.json",
    )
    parser.add_argument("--config", type=Path, default=ROOT / "config" / "t70.yaml")
    parser.add_argument(
        "--out", type=Path, default=ROOT / "reports" / "validation-comparisons"
    )
    return parser.parse_args(argv)


def checked_scores(saved: dict[str, Any], row_id: np.ndarray, model: str) -> np.ndarray:
    """A model's validation scores, from the file the table used, checked by SHA-256."""
    source = saved["inputs"][model]
    path = Path(source["path"])
    if file_sha256(path) != source["sha256"]:
        raise ContractError(f"{path} is not the file the table was computed from.")
    return table_script.aligned_scores(
        path, row_id, table_script.RESPONSE_BUNDLE_SHA256
    )


def triple(result: MetricResult) -> list[float]:
    """Point value and interval."""
    return [result.value, result.ci_low, result.ci_high]


def compare(results_path: Path, config_path: Path) -> dict[str, Any]:
    """Every comparison, as a JSON-ready mapping."""
    saved = json.loads(results_path.read_text(encoding="utf-8"))
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    results = {
        model: {
            m: table_script.metric_result(saved["results"][model][m]) for m in METRICS
        }
        for model in saved["results"]
    }
    outcomes_source = saved["inputs"]["outcomes"]
    outcomes_path = Path(outcomes_source["path"])
    if file_sha256(outcomes_path) != outcomes_source["sha256"]:
        raise ContractError(f"{outcomes_path} is not the table's outcomes file.")
    outcomes = pd.read_parquet(outcomes_path)
    row_id = outcomes["row_id"].to_numpy(dtype=np.int64)
    y = outcomes["y"].to_numpy()
    t = outcomes["t"].to_numpy()
    scores = {m: checked_scores(saved, row_id, m) for m in saved["results"]}

    x, response = results["x_learner"], results["response_model"]
    primary_k = float(config["k1"]["primary_k"])
    contacts = int(primary_k * len(y))
    x_vs_response = {
        "metrics": {
            m: {
                "x_learner": triple(x[m]),
                "response_model": triple(response[m]),
                "difference": triple(paired_difference(x[m], response[m])),
            }
            for m in METRICS
        },
        "at_primary_k": {
            "k": primary_k,
            "contacts": contacts,
            **k1_conversions(x["uplift_at_20"], response["uplift_at_20"], contacts),
        },
        "spearman_scores": float(
            spearmanr(scores["x_learner"], scores["response_model"]).statistic
        ),
    }

    decile_path = ROOT / config["decile_table"]
    if file_sha256(decile_path) != config["decile_table_sha256"]:
        raise ContractError(f"{decile_path} is not the champion's frozen decile table.")
    table = DecileTable.from_dict(json.loads(decile_path.read_text(encoding="utf-8")))
    example = ProfitExample.from_mapping(config["profit_example"])
    if example.k != 0.2:
        raise ContractError(
            "The table's saved uplift@k covers k = 0.2 for this example."
        )
    profit = profit_comparison(
        y,
        t,
        scores[CHAMPION],
        table,
        load_decision_settings().min_control_events_per_decile,
        example,
        results[CHAMPION]["uplift_at_20"],
        response["uplift_at_20"],
    )
    return {
        "split_name": "validation",
        "rows": len(y),
        "bootstrap": saved["bootstrap"],
        "resample_fingerprint": x["qini"].resample_fingerprint,
        "evaluation_fingerprint": x["qini"].evaluation_fingerprint,
        "inputs": {
            name: {"file": Path(path).name, "sha256": file_sha256(Path(path))}
            for name, path in (
                ("results", results_path),
                *((m, saved["inputs"][m]["path"]) for m in saved["inputs"]),
                ("decile_table", decile_path),
            )
        },
        "x_learner_vs_response": x_vs_response,
        "profit_example": {"inputs": config["profit_example"], **profit},
        "provenance": {"git_commit": git_commit(), "git_dirty": git_dirty()},
        "library": asdict(x["qini"])["library"],
        "library_version": asdict(x["qini"])["library_version"],
    }


def cell(values: list[float], digits: int) -> str:
    """Point value and interval for the Markdown tables."""
    point, low, high = values
    return f"{point:,.{digits}f} [{low:,.{digits}f}, {high:,.{digits}f}]"


def markdown(result: dict[str, Any]) -> str:
    """The report tables."""
    xr = result["x_learner_vs_response"]
    lines = [
        "# X-learner against the response model, and the profit example (validation)",
        "",
        (
            "Produced by `scripts/validation_comparisons.py` from the champion–challenger "
            "table's saved resamples. Validation split, preliminary. 95% percentile "
            "intervals, 1,000 within-arm resamples, seed 42; every difference is paired."
        ),
        "",
        "## X-learner minus response model",
        "",
        "| Metric | X-learner | Response model | Difference |",
        "|---|---|---|---|",
    ]
    for metric, row in xr["metrics"].items():
        lines.append(
            f"| {metric} | {cell(row['x_learner'], 6)} | "
            f"{cell(row['response_model'], 6)} | {cell(row['difference'], 6)} |"
        )
    at_k = xr["at_primary_k"]
    lines += [
        "",
        (
            f"At k = {at_k['k']} ({at_k['contacts']:,} contacts), incremental "
            "conversions: "
            f"X-learner {cell([at_k['uplift']['value'], *at_k['uplift']['ci']], 1)}, "
            "response model "
            f"{cell([at_k['response']['value'], *at_k['response']['ci']], 1)}, "
            "difference "
            f"{cell([at_k['difference']['value'], *at_k['difference']['ci']], 1)}."
        ),
        "",
        (
            "Spearman's rank correlation between the two models' scores: "
            f"{xr['spearman_scores']:.4f} ({result['rows']:,} rows)."
        ),
        "",
        "## Profit example",
        "",
    ]
    profit = result["profit_example"]
    inputs = profit["inputs"]
    lines.append(
        f"m = {inputs['median_order_value']} x {inputs['gross_margin']} = "
        f"{profit['margin_per_conversion']:.3f} per incremental conversion; "
        f"c = impressions x {inputs['cpm']} / 1000 per contact. Assumptions, not "
        "measurements."
    )
    for name, scenario in profit["scenarios"].items():
        lines += [
            "",
            (
                f"### {name.replace('_', ' ')}: c = {scenario['cost_per_contact']:.4f}, "
                f"c/m = {scenario['cost_over_margin']:.6f}"
            ),
            "",
            "| Policy | Contacts | Incremental conversions | Incremental profit |",
            "|---|---|---|---|",
        ]
        for policy, row in scenario["policies"].items():
            lines.append(
                f"| {policy} | {row['contacts']:,} | "
                f"{cell(row['incremental_conversions'], 1)} | "
                f"{cell(row['incremental_profit'], 0)} |"
            )
        lines.append("")
        for pair, values in scenario["paired_differences"].items():
            lines.append(f"- {pair}: {cell(values, 0)}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    """Compute and write the comparisons."""
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    args = parse_args(argv)
    result = compare(args.results, args.config)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.with_suffix(".json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )
    args.out.with_suffix(".md").write_text(markdown(result), encoding="utf-8")
    logger.info("wrote %s.json and .md", args.out)


if __name__ == "__main__":
    main()
