"""Copy the champion–challenger table into the website's evidence file (T77).

The website's Model evidence page reads ``src/netlift/web/static/evidence.json``. This
script writes it from ``reports/t57-champion-challenger.json``, so the page's numbers
are copied by script, never by hand. The file holds aggregate metrics only: no rows,
scores or outcomes.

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
OUT = ROOT / "src" / "netlift" / "web" / "static" / "evidence.json"
FIELDS = ("value", "ci_low", "ci_high")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Read the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--report", type=Path, default=REPORT)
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
    args.out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    logger.info("wrote %s from %s", args.out, args.report)


if __name__ == "__main__":
    main()
