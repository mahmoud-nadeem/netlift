"""T65: the numbers for docs/final-report/09-error-analysis.md, written to reports/t65/.

Criteo, target conversion, VALIDATION split only. The locked test split is never
opened: the script asserts this at the end. It does not train anything and it does not
re-run K1 (ADR 0008: K1 ran once; a repeat needs an amendment first). K1 is read from
the frozen record and checked against it.

It writes, in one folder per model, reports/t65/<model>/:
    deciles.json, calibration.json, k1.json, segment_audit.json, manifest.json
    t65-error-analysis.md   (the same Markdown that is printed)

Usage (PowerShell):
    .venv\\Scripts\\python scripts\\t65_error_analysis.py `
        --scores data\\processed\\t57-champion\\<file>.parquet --score-column <column>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd
import yaml

from netlift.data.pipeline import load_splits
from netlift.utils.errors import ContractError

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1]
FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]

# ADR 0009: control-arm conversions per champion validation decile, decile 1 first.
ADR_0009_CONTROL_COUNTS = (686, 52, 9, 7, 12, 6, 11, 18, 7, 4)
K1_REL_TOL = 1e-9  # config/t70.yaml: interval bounds are compared with this


def _fmt(value: float, digits: int = 1, *, signed: bool = False) -> str:
    text = f"{value:+.{digits}f}" if signed else f"{value:.{digits}f}"
    return text.replace("-", "\u2212")


def _interval(low: float, high: float, digits: int = 1) -> str:
    return f"[{_fmt(low, digits)}, {_fmt(high, digits)}]"


def _md_table(headers: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines.extend("| " + " | ".join(row) + " |" for row in rows)
    return lines


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _git_state() -> dict[str, Any]:
    def run(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()

    try:
        return {"commit": run("rev-parse", "HEAD"), "dirty": bool(run("status", "-s"))}
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "dirty": None}


def _read_yaml(name: str) -> dict[str, Any]:
    with (ROOT / "config" / name).open() as handle:
        loaded: dict[str, Any] = yaml.safe_load(handle)
    return loaded


# ------------------------------------------------------------------- inputs
def load_aligned_scores(
    path: Path, column: str, row_id: npt.NDArray[np.int64]
) -> FloatArray:
    """Scores in the validation matrix's order, merged strictly on row_id."""
    if path.suffix == ".parquet":
        frame = pd.read_parquet(path)
    elif path.suffix == ".csv":
        frame = pd.read_csv(path)
    else:
        raise ContractError(f"Scores must be .parquet or .csv, got {path.name!r}.")
    for name in ("row_id", column):
        if name not in frame.columns:
            raise ContractError(
                f"{path.name} has no column {name!r}; columns: {list(frame.columns)}."
            )
    frame = frame[["row_id", column]]
    if len(frame) != len(row_id):
        raise ContractError(
            f"{path.name} has {len(frame)} rows; the validation split has {len(row_id)}."
        )
    merged = pd.DataFrame({"row_id": row_id}).merge(
        frame, on="row_id", how="left", validate="one_to_one"
    )
    scores = merged[column].to_numpy(dtype=np.float64)
    if not np.isfinite(scores).all():
        raise ContractError(
            "Some validation rows have no finite score after the merge."
        )
    return scores


# ------------------------------------------------------------ cells and intervals
def assign_deciles(scores: FloatArray, n_deciles: int) -> IntArray:
    """Decile 1 = highest scores. A score equal to an edge goes to the higher decile."""
    edges = np.quantile(scores, [1.0 - i / n_deciles for i in range(1, n_deciles)])
    crossed = np.searchsorted(edges[::-1], scores, side="right")
    return (n_deciles - crossed).astype(np.int64)


def cells(
    group: IntArray, n_groups: int, t: npt.NDArray[Any], y: npt.NDArray[Any]
) -> dict[str, IntArray]:
    """Rows and conversions per group and arm; group ids are 0-based."""
    treated, control = t == 1, t == 0
    converted = y == 1

    def count(mask: npt.NDArray[np.bool_]) -> IntArray:
        return np.bincount(group[mask], minlength=n_groups).astype(np.int64)

    return {
        "n_t": count(treated),
        "c_t": count(treated & converted),
        "n_c": count(control),
        "c_c": count(control & converted),
    }


def undefined_mask(cell: dict[str, IntArray]) -> npt.NDArray[np.bool_]:
    """Groups with no treated or no control rows: uplift is undefined there."""
    return np.asarray((cell["n_t"] == 0) | (cell["n_c"] == 0))


def binomial_uplift_draws(
    cell: dict[str, IntArray], n_resamples: int, seed: int
) -> FloatArray:
    """Within-arm bootstrap per group, as ADR 0009: Binomial(n_arm, rate_arm) draws.

    Groups with an empty arm are skipped: their column is NaN, never an epsilon.
    """
    ok = ~undefined_mask(cell)
    draws = np.full((n_resamples, len(ok)), np.nan)
    if ok.any():
        rng = np.random.default_rng(seed)
        n_t, n_c = cell["n_t"][ok], cell["n_c"][ok]
        size = (n_resamples, int(ok.sum()))
        treated = rng.binomial(n_t, cell["c_t"][ok] / n_t, size=size) / n_t
        control = rng.binomial(n_c, cell["c_c"][ok] / n_c, size=size) / n_c
        draws[:, ok] = treated - control
    return draws


def percentile_interval(
    draws: FloatArray, level: float
) -> tuple[FloatArray, FloatArray]:
    """Percentile interval per column; NaN columns stay NaN."""
    tail = (1.0 - level) / 2.0 * 100.0
    low = np.full(draws.shape[1], np.nan)
    high = np.full(draws.shape[1], np.nan)
    ok = ~np.isnan(draws).any(axis=0)
    if ok.any():
        lo, hi = np.percentile(draws[:, ok], [tail, 100.0 - tail], axis=0)
        low[ok], high[ok] = lo, hi
    return low, high


def point_uplift(cell: dict[str, IntArray]) -> FloatArray:
    """Treated rate minus control rate; NaN where an arm is empty."""
    ok = ~undefined_mask(cell)
    out = np.full(len(ok), np.nan)
    out[ok] = cell["c_t"][ok] / cell["n_t"][ok] - cell["c_c"][ok] / cell["n_c"][ok]
    return out


def _num(value: float) -> float | None:
    return None if not np.isfinite(value) else float(value)


def _rate(converted: int, n: int) -> str:
    return "Undefined" if n == 0 else f"{converted / n:.5f}"


def _uplift_cell(point: float, low: float, high: float) -> str:
    if not np.isfinite(point):
        return "Undefined (CI N/A)"
    return f"{point:+.5f} [{low:+.5f}, {high:+.5f}]"


def verdict(
    low: float, high: float, control_events: int, minimum: int, *, undefined: bool
) -> str:
    if undefined:
        return "undefined (empty arm)"
    if control_events < minimum:
        return "insufficient_control_data"
    if low > 0:
        return "confident: contact"
    if high < 0:
        return "confident: suppress"
    return "insufficient_evidence"


def calibration_reading(
    low: float, high: float, control_events: int, minimum: int, *, undefined: bool
) -> str:
    if undefined:
        return "not assessable (empty arm)"
    if control_events < minimum:
        return "not assessable (insufficient control data)"
    if low > 0:
        return "over-predicts"
    if high < 0:
        return "under-predicts"
    return "straddles zero"


# ----------------------------------------------------------------------- sections
def decile_sections(
    scores: FloatArray,
    t: npt.NDArray[Any],
    y: npt.NDArray[Any],
    decision: dict[str, Any],
    score_kind: str,
) -> tuple[list[str], dict[str, Any], dict[str, Any]]:
    n_deciles = int(decision["n_deciles"])
    level = float(decision["confidence_level"])
    n_resamples = int(decision["n_resamples"])
    seed = int(decision["seed"])
    minimum = int(decision["min_control_events_per_decile"])

    decile = assign_deciles(scores, n_deciles)
    cell = cells(decile - 1, n_deciles, t, y)
    rows_per = cell["n_t"] + cell["n_c"]
    undefined = undefined_mask(cell)
    predicted = np.full(n_deciles, np.nan)
    nonempty = rows_per > 0
    sums = np.bincount(decile - 1, weights=scores, minlength=n_deciles)
    predicted[nonempty] = sums[nonempty] / rows_per[nonempty]
    measured = point_uplift(cell)
    draws = binomial_uplift_draws(cell, n_resamples, seed)
    m_low, m_high = percentile_interval(draws, level)
    d_low, d_high = percentile_interval(predicted - draws, level)

    table_rows, cal_rows, records = [], [], []
    for i in range(n_deciles):
        control_events = int(cell["c_c"][i])
        n_rows = int(rows_per[i])
        und = bool(undefined[i])
        v = verdict(m_low[i], m_high[i], control_events, minimum, undefined=und)
        reading = calibration_reading(
            d_low[i], d_high[i], control_events, minimum, undefined=und
        )
        table_rows.append(
            [
                str(i + 1),
                f"{n_rows:,}",
                f"{int(cell['n_t'][i]):,}",
                f"{int(cell['n_c'][i]):,}",
                str(control_events),
                _rate(int(cell["c_t"][i]), int(cell["n_t"][i])),
                _rate(int(cell["c_c"][i]), int(cell["n_c"][i])),
                _uplift_cell(measured[i], m_low[i], m_high[i]),
                v,
            ]
        )
        if und:
            cal_rows.append(
                [str(i + 1), "N/A", "Undefined (CI N/A)", "N/A", "N/A", "N/A", reading]
            )
        else:
            cal_rows.append(
                [
                    str(i + 1),
                    f"{predicted[i]:+.5f}",
                    _uplift_cell(measured[i], m_low[i], m_high[i]),
                    (
                        f"{predicted[i] - measured[i]:+.5f} "
                        f"[{d_low[i]:+.5f}, {d_high[i]:+.5f}]"
                    ),
                    _fmt(predicted[i] * n_rows, 1, signed=True),
                    (
                        f"{_fmt(measured[i] * n_rows, 1, signed=True)} "
                        f"{_interval(m_low[i] * n_rows, m_high[i] * n_rows)}"
                    ),
                    reading,
                ]
            )
        records.append(
            {
                "decile": i + 1,
                "n_rows": n_rows,
                "n_treated": int(cell["n_t"][i]),
                "n_control": int(cell["n_c"][i]),
                "control_conversions": control_events,
                "mean_score": _num(predicted[i]),
                "measured_uplift": _num(measured[i]),
                "measured_ci": [_num(m_low[i]), _num(m_high[i])],
                "predicted_minus_measured_ci": [_num(d_low[i]), _num(d_high[i])],
                "verdict_recomputed": v,
                "calibration_reading": reading,
            }
        )

    counts = tuple(int(c) for c in cell["c_c"])
    matches = counts == ADR_0009_CONTROL_COUNTS
    empty = [str(i + 1) for i in range(n_deciles) if rows_per[i] == 0]
    one_arm = [str(i + 1) for i in range(n_deciles) if undefined[i] and rows_per[i] > 0]
    distinct = int(np.unique(scores).size)

    md = ["## Decile table (validation, recomputed)", ""]
    md += [
        (
            f"Method: {n_resamples} within-arm binomial resamples per decile, seed {seed}, "
            f"{level:.0%} percentile intervals (ADR 0009). Abstention threshold: "
            f"{minimum} control conversions. Deciles with an empty arm are not "
            "bootstrapped: the point estimate is Undefined and the interval N/A. The "
            "verdicts in `artifacts/champion/decile_table.json` are authoritative for "
            "the champion; the verdict column here is a recomputation."
        ),
        "",
        f"Score diagnostics: {distinct:,} distinct score values in {len(scores):,} "
        f"rows. Empty deciles: {', '.join(empty) or 'none'}. Deciles with one arm "
        f"only: {', '.join(one_arm) or 'none'}."
        + (
            " Empty deciles come from tied scores: repeated quantile edges send "
            "every tied row to the higher decile (ADR 0009 rule), so the lower "
            "deciles can hold no rows."
            if empty
            else ""
        ),
        "",
    ]
    md += _md_table(
        [
            "Decile",
            "Rows",
            "Treated",
            "Control",
            "Control conv.",
            "Treated rate",
            "Control rate",
            "Uplift [95% CI]",
            "Verdict",
        ],
        table_rows,
    )
    md += ["", f"Control conversions per decile: **{', '.join(map(str, counts))}**."]
    md += [
        "ADR 0009 check (applies to the champion's scores only): "
        + (
            "matches 686, 52, 9, 7, 12, 6, 11, 18, 7, 4."
            if matches
            else "differs from ADR 0009's champion counts (expected for any other model)."
        )
    ]
    thin = [
        str(i + 1)
        for i in range(n_deciles)
        if not undefined[i] and cell["c_c"][i] < minimum
    ]
    md += [f"Deciles below the threshold: {', '.join(thin) or 'none'}.", ""]

    cal_data: dict[str, Any]
    if score_kind == "uplift":
        md += ["## Calibration, predicted against measured (K5)", ""]
        md += _md_table(
            [
                "Decile",
                "Predicted uplift",
                "Measured uplift [95% CI]",
                "Predicted \u2212 measured [95% CI]",
                "Predicted incr. conv.",
                "Measured incr. conv. [95% CI]",
                "Reading",
            ],
            cal_rows,
        )
        md += [
            "",
            (
                "Predicted = mean score in the decile (ITT-scale). Incremental "
                "conversions = uplift \u00d7 rows in the decile. The predicted value is "
                "fixed, so its interval comes from the measured draws only. A wide "
                "interval is never read as calibrated."
            ),
            "",
        ]
        cal_data = {"deciles": records}
    else:
        md += [
            "## Calibration (K5)",
            "",
            (
                "Skipped: this is a response model. Its score is P(Y=1 | X, T=1), not an "
                "uplift, so it predicts no incremental effect to compare with the "
                "measured one (Specification, replay step 7). The decile table above is "
                "still valid: it shows the measured uplift of the customers a response "
                "ranking puts in each decile."
            ),
            "",
        ]
        cal_data = {"skipped": "response model: no predicted incremental effect"}
    data = {
        "n_resamples": n_resamples,
        "seed": seed,
        "confidence_level": level,
        "min_control_events_per_decile": minimum,
        "matches_adr_0009_control_counts": matches,
        "distinct_scores": distinct,
        "empty_deciles": [int(d) for d in empty],
        "one_arm_deciles": [int(d) for d in one_arm],
        "deciles": records,
    }
    return md, data, cal_data


def _ci_pair(block: dict[str, Any]) -> tuple[float, float, float]:
    ci = block["ci"] if "ci" in block else [block["ci_low"], block["ci_high"]]
    return float(block["value"]), float(ci[0]), float(ci[1])


def k1_section() -> tuple[list[str], dict[str, Any]]:
    """K1 from the frozen record. Nothing is recomputed (ADR 0008, item 8)."""
    t70 = _read_yaml("t70.yaml")
    expected = t70["rehearsal_expected_k1"]
    primary_k = t70["k1"]["primary_k"]
    names = ("uplift", "response", "difference")
    frozen = {name: _ci_pair(expected[name]) for name in names}
    source = "config/t70.yaml (rehearsal_expected_k1)"
    note = "reports/k1-result.json not found; showing the frozen values."
    result_file = ROOT / "reports" / "k1-result.json"
    if result_file.exists():
        try:
            loaded = json.loads(result_file.read_text())
            current = {name: _ci_pair(loaded[name]) for name in names}
            same = all(
                np.allclose(current[n], frozen[n], rtol=K1_REL_TOL, atol=0.0)
                for n in names
            )
            frozen, source = current, "reports/k1-result.json"
            note = (
                "Matches the frozen expectation in config/t70.yaml."
                if same
                else "DIFFERS from the frozen expectation in config/t70.yaml."
            )
        except (KeyError, TypeError, ValueError):
            note = (
                "reports/k1-result.json has a different layout than expected; "
                "showing the frozen values from config/t70.yaml."
            )
    u, r, d = frozen["uplift"], frozen["response"], frozen["difference"]
    contains_zero = d[1] <= 0.0 <= d[2]
    reading = (
        "The interval contains zero: the policies are not distinguishable on this split."
        if contains_zero
        else (
            "The interval lies above zero, in favour of the uplift policy."
            if d[1] > 0
            else "The interval lies below zero, in favour of the response policy."
        )
    )
    k4: dict[str, Any] = t70.get("k4") or {}
    md = ["## K1: T-learner against response model (validation)", ""]
    md += [
        "_Model-independent: the same frozen record for every run of this script._",
        "",
    ]
    md += [
        f"Source: {source}. {note} Not recomputed here.",
        "",
        (
            f"- Setting: Criteo, conversion, k = {primary_k}, 1,000 paired within-arm "
            "resamples, seed 42, 95% percentile intervals, tie-aware uplift@k (ADR 0007)."
        ),
        (
            f"- T-learner policy: {_fmt(u[0])} incremental conversions "
            f"(95% CI {_interval(u[1], u[2])})."
        ),
        (
            f"- Response-model policy: {_fmt(r[0])} incremental conversions "
            f"(95% CI {_interval(r[1], r[2])})."
        ),
        (
            f"- **Difference (uplift minus response): {_fmt(d[0], 1, signed=True)} "
            f"incremental conversions (95% CI {_interval(d[1], d[2])}).**"
        ),
        f"- {reading}",
        "",
    ]
    if k4:
        k4_ci: list[Any] = k4["ci"]
        k4_value = float(k4["value"])  # type: ignore[arg-type]
        k4_low, k4_high = float(k4_ci[0]), float(k4_ci[1])
        md += [
            "## K4: negative control (validation, from #119)",
            "",
            (
                f"- Qini coefficient {_fmt(k4_value, 4)}, 95% CI "
                f"{_interval(k4_low, k4_high, 4)}; the interval "
                f"{'contains' if k4_low <= 0 <= k4_high else 'does NOT contain'} zero."
            ),
            "",
        ]
    data = {
        "source": source,
        "note": note,
        "k": primary_k,
        "uplift": list(u),
        "response": list(r),
        "difference": list(d),
        "difference_interval_contains_zero": bool(contains_zero),
    }
    return md, data


def targeting_weights(scores: FloatArray, k: float) -> FloatArray:
    """Top-int(kN) selection; rows tied at the cut share the places (ADR 0007)."""
    n_total = len(scores)
    n_select = int(n_total * k)
    if n_select < 1:
        raise ContractError(f"k={k} selects no rows.")
    cut = np.partition(scores, n_total - n_select)[n_total - n_select]
    above = scores > cut
    tied = scores == cut
    weights = above.astype(np.float64)
    weights[tied] = (n_select - int(above.sum())) / int(tied.sum())
    return weights


def segment_sections(
    features: pd.DataFrame,
    scores: FloatArray,
    t: npt.NDArray[Any],
    y: npt.NDArray[Any],
    decision: dict[str, Any],
    k: float,
    n_bins: int,
) -> tuple[list[str], dict[str, Any]]:
    level = float(decision["confidence_level"])
    n_resamples = int(decision["n_resamples"])
    seed = int(decision["seed"])
    weights = targeting_weights(scores, k)
    rows, records = [], []
    for column in features.columns:
        bins = pd.qcut(features[column], q=n_bins, labels=False, duplicates="drop")
        group = np.asarray(bins, dtype=np.int64)
        n_groups = int(group.max()) + 1
        cell = cells(group, n_groups, t, y)
        measured = point_uplift(cell)
        low, high = percentile_interval(
            binomial_uplift_draws(cell, n_resamples, seed), level
        )
        size = cell["n_t"] + cell["n_c"]
        rate = np.bincount(group, weights=weights, minlength=n_groups) / size
        for b in range(n_groups):
            ratio = float(rate[b] / k)
            rows.append(
                [
                    str(column),
                    f"Q{b + 1}/{n_groups}",
                    f"{int(size[b]):,}",
                    f"{rate[b]:.4f}",
                    f"{ratio:.2f}",
                    _uplift_cell(measured[b], low[b], high[b]),
                ]
            )
            records.append(
                {
                    "feature": str(column),
                    "bin": b + 1,
                    "n_bins": n_groups,
                    "targeting_rate": float(rate[b]),
                    "ratio_to_overall": ratio,
                    "measured_uplift": _num(measured[b]),
                    "measured_ci": [_num(low[b]), _num(high[b])],
                }
            )
    ranked = sorted(records, key=lambda r: abs(float(str(r["ratio_to_overall"])) - 1.0))
    extremes = ranked[-5:][::-1]
    md = [f"## Segment audit: targeting rates at k = {k} (structural only)", ""]
    md += [
        (
            "Criteo's features are anonymised, so bins are feature quartiles and say "
            "nothing about who the customers are. Targeting rate = share of the bin in "
            f"the top {k:.0%} by score (ties at the cut share the places). Ratio = "
            "targeting rate / overall rate (1.00 = no skew). Measured uplift is the "
            "treated minus control rate in the bin, with a within-arm binomial interval."
        ),
        "",
        "Largest skews:",
        "",
    ]
    md += [
        f"- {r['feature']} Q{r['bin']}/{r['n_bins']}: ratio {r['ratio_to_overall']:.2f}"
        for r in extremes
    ]
    md += [""]
    md += _md_table(
        [
            "Feature",
            "Bin",
            "Rows",
            "Targeting rate",
            "Ratio",
            "Measured uplift [95% CI]",
        ],
        rows,
    )
    md += [""]
    return md, {"k": k, "n_bins": n_bins, "rows": records}


def derive_model_name(path: Path) -> str:
    """Label taken from the path: parent folder and file name without extension."""
    return " / ".join(part for part in (path.parent.name, path.stem) if part)


def slugify(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-").lower() or "model"


# ---------------------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scores", type=Path, required=True)
    parser.add_argument("--score-column", default="uplift_score")
    parser.add_argument(
        "--score-kind",
        choices=("uplift", "response"),
        default="uplift",
        help="response = P(Y=1|X,T=1); calibration against uplift is then skipped",
    )
    parser.add_argument(
        "--model-name", default=None, help="label; default is taken from the path"
    )
    parser.add_argument("--scores-sha256", default=None)
    parser.add_argument(
        "--k", type=float, default=None, help="default: t70.yaml k1.primary_k"
    )
    parser.add_argument("--n-bins", type=int, default=4)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "reports" / "t65")
    args = parser.parse_args(argv)

    scores_sha = _sha256(args.scores)
    if args.scores_sha256 and args.scores_sha256.lower() != scores_sha:
        raise ContractError(
            f"SHA-256 of {args.scores.name} is {scores_sha}, not the given hash."
        )

    decision = _read_yaml("decision.yaml")
    k = (
        args.k
        if args.k is not None
        else float(_read_yaml("t70.yaml")["k1"]["primary_k"])
    )

    splits = load_splits("criteo", "conversion")
    valid = splits.validation
    if valid.meta.split_name != "validation":
        raise ContractError("Expected the validation split.")
    scores = load_aligned_scores(args.scores, args.score_column, valid.row_id)
    t, y = valid.t, valid.y
    logger.info("Validation rows: %d; scores from %s", len(scores), args.scores.name)

    model_name = args.model_name or derive_model_name(args.scores)
    md = [f"# T65 error analysis numbers: {model_name}", ""]
    md += [
        f"**Model:** {model_name} ({args.score_kind} score)",
        "",
        (
            f"Criteo, conversion, validation split ({len(scores):,} rows). "
            f"Scores: `{args.scores.name}` (column `{args.score_column}`, SHA-256 "
            f"`{scores_sha}`). Validation numbers only. T70 is complete: K1 was also "
            "inconclusive on the locked test split "
            "(`reports/t70/locked-test-result.json`)."
        ),
        "",
    ]
    decile_md, decile_data, cal_data = decile_sections(
        scores, t, y, decision, args.score_kind
    )
    k1_md, k1_data = k1_section()
    seg_md, seg_data = segment_sections(valid.X, scores, t, y, decision, k, args.n_bins)
    md += decile_md + k1_md + seg_md

    if splits.test.is_open:
        raise ContractError("The locked test split was opened. T65 must not do that.")

    out = args.out_dir / slugify(
        model_name
    )  # one folder per model: runs do not overwrite
    out.mkdir(parents=True, exist_ok=True)
    manifest = {
        "task": "T65",
        "created_utc": datetime.now(UTC).isoformat(),
        "git": _git_state(),
        "split": "validation",
        "test_split_opened": False,
        "scores_file": args.scores.name,
        "scores_sha256": scores_sha,
        "score_column": args.score_column,
        "score_kind": args.score_kind,
        "model_name": model_name,
        "k": k,
        "decision_config": decision,
        "config_sha256": {
            name: _sha256(ROOT / "config" / name)
            for name in ("decision.yaml", "t70.yaml")
        },
    }
    for name, payload in (
        ("deciles.json", decile_data),
        ("calibration.json", cal_data),
        ("k1.json", k1_data),
        ("segment_audit.json", seg_data),
        ("manifest.json", manifest),
    ):
        (out / name).write_text(json.dumps(payload, indent=2) + "\n")
    text = "\n".join(md) + "\n"
    (out / "t65-error-analysis.md").write_text(text, encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    print(text)
    logger.info("Wrote %s", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
