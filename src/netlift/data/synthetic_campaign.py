"""A synthetic marketing campaign with a known true uplift, for the website demo and tests.

Every customer gets readable columns (recency, frequency, basket, channel, tenure), a
randomised treatment flag and a conversion outcome. The true uplift of each customer is
known because the generator sets it: it is a function of the columns, through five
segments, one of which the contact hurts (sleeping dogs). Two columns are there to test a
model, not to describe customers:

- ``preferred_category`` is drawn at random and affects nothing;
- ``site_visits_30d`` raises the chance of buying with or without contact, but never the
  uplift, so a model that only learns purchase likelihood ranks the wrong customers.

The true uplift is written to its own file and never to the training file.

Nothing produced here is a result: the effect sizes are chosen, not measured. The defaults
are module constants until the locked-split opening (ADR 0010, P4 freezes ``config/``);
they move to ``config/synthetic_campaign.yaml`` afterwards.

Usage::

    python -m netlift.data.synthetic_campaign --rows 200000 --seed 7 \
        --out data/synthetic/campaign.parquet
"""

from __future__ import annotations

import argparse
import io
import logging
import math
import sys
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pandas as pd

from netlift.utils.errors import ContractError

logger = logging.getLogger(__name__)

FloatArray = npt.NDArray[np.float64]

# ----------------------------------------------------------------- the campaign
DEFAULT_ROWS = 200_000  # customers in one generated campaign
DEFAULT_SEED = 7  # any integer; the same seed gives the same campaign
DEFAULT_TREATED_SHARE = 0.5  # share of customers contacted, assigned at random
MIN_ROWS = 10  # fewer rows cannot hold both arms and every segment
MAX_FILE_BYTES = 100 * 1024**2  # largest training file written (about 100 MB)
SIZE_ESTIMATE_ROWS = 2_000  # rows written to memory to estimate the bytes per row
SIZE_MARGIN = 1.10  # safety factor on the size estimate

# ---------------------------------------------------------------- the customers
TENURE_MEAN_MONTHS = 24.0  # mean months since the first order (exponential)
TENURE_MAX_MONTHS = 120  # tenure is capped at ten years
NEW_CUSTOMER_MAX_TENURE = 6  # a customer is new for their first six months
RECENCY_MEAN_DAYS = 108.0  # mean days since the last order (exponential)
RECENCY_MAX_DAYS = 730  # recency is capped at two years
ORDERS_MEAN_RECENT = 8.5  # mean orders in 12 months for a customer who just ordered
ORDERS_RECENCY_DECAY_DAYS = 150.0  # order frequency falls with recency at this scale
BASKET_MEDIAN = 45.0  # median average basket, in currency units
BASKET_SIGMA = 0.6  # spread of the average basket (log-normal sigma)
CHANNELS = ("email", "sms", "app")  # the channel each customer is reached through
CHANNEL_SHARES = (0.35, 0.45, 0.2)  # share per channel; SMS sets the sleeping dogs
CATEGORIES = ("fashion", "home", "beauty", "sports", "electronics", "grocery")  # noise
VISITS_MEAN_30D = 2.0  # mean site visits in 30 days, independent of everything else

# --------------------------------------------- purchase without contact (baseline)
BASELINE_FLOOR = 0.012  # lowest baseline; above the sleeping dogs' harm, so p1 >= 0
BASELINE_CEILING = 0.30  # highest baseline
BASELINE_INTERCEPT = -4.4  # logit intercept; sets the low overall conversion rate
BASELINE_RECENCY_COEF = -0.6  # per 100 days since the last order
BASELINE_ORDERS_COEF = 0.5  # per unit of log(1 + orders in 12 months)
BASELINE_BASKET_COEF = 0.2  # per unit of log(average basket / median)
BASELINE_VISITS_COEF = 0.9  # per unit of log(1 + site visits): purchase, not uplift

# ------------------------------------------------------------------ the uplift
LAPSING_DAYS = 95  # from here a customer is lapsing: the contact can win them back
LAPSED_DAYS = 180  # beyond this a customer is gone: the contact changes nothing
LOYAL_ORDERS = 8  # this many orders in 12 months: they buy anyway
SLEEPING_DOG_CHANNEL = "sms"  # new customers reached by SMS are put off by the contact
SEGMENT_UPLIFT = {  # true uplift, in conversion probability, by segment
    "sleeping_dog": -0.010,  # new customers on SMS: the contact hurts
    "lost_cause": 0.0,  # lapsed for more than LAPSED_DAYS: no effect
    "sure_thing": 0.0,  # loyal customers: they buy anyway
    "persuadable": 0.010,  # lapsing customers: the contact wins them back
    "steady": 0.002,  # recent, not loyal: a small nudge
}

CUSTOMER_COLUMNS = (
    "customer_id",
    "days_since_last_order",
    "orders_last_12m",
    "avg_basket",
    "channel",
    "tenure_months",
    "is_new_customer",
    "preferred_category",
    "site_visits_30d",
)
TRAINING_COLUMNS = (*CUSTOMER_COLUMNS, "treatment", "conversion")
TRUTH_COLUMNS = ("customer_id", "true_uplift", "segment")
FORMATS = (".csv", ".parquet")


def generate_customers(n_rows: int, rng: np.random.Generator) -> pd.DataFrame:
    """The customer columns, before any treatment or outcome."""
    tenure = np.minimum(
        1 + np.floor(rng.exponential(TENURE_MEAN_MONTHS, n_rows)), TENURE_MAX_MONTHS
    ).astype(np.int64)
    is_new = tenure <= NEW_CUSTOMER_MAX_TENURE
    days = np.minimum(
        1 + np.floor(rng.exponential(RECENCY_MEAN_DAYS, n_rows)), RECENCY_MAX_DAYS
    ).astype(np.int64)
    days = np.where(is_new, np.minimum(days, tenure * 30), days)
    rate = (
        ORDERS_MEAN_RECENT
        * np.exp(-days / ORDERS_RECENCY_DECAY_DAYS)
        * np.minimum(1.0, tenure / 12)
    )
    orders = rng.poisson(rate).astype(np.int64)
    orders = np.where(days <= 365, np.maximum(orders, 1), 0)
    basket = np.round(rng.lognormal(math.log(BASKET_MEDIAN), BASKET_SIGMA, n_rows), 2)
    channel = rng.choice(np.array(CHANNELS), size=n_rows, p=CHANNEL_SHARES)
    category = rng.choice(np.array(CATEGORIES), size=n_rows)
    visits = rng.poisson(VISITS_MEAN_30D, n_rows).astype(np.int64)
    width = max(7, len(str(n_rows)))
    return pd.DataFrame(
        {
            "customer_id": [f"C{i:0{width}d}" for i in range(1, n_rows + 1)],
            "days_since_last_order": days,
            "orders_last_12m": orders,
            "avg_basket": basket,
            "channel": channel,
            "tenure_months": tenure,
            "is_new_customer": is_new.astype(np.int64),
            "preferred_category": category,
            "site_visits_30d": visits,
        }
    )


def assign_segments(customers: pd.DataFrame) -> pd.Series:
    """Each customer's segment, from the columns only, the first matching rule winning."""
    days = customers["days_since_last_order"].to_numpy()
    conditions = [
        (customers["is_new_customer"].to_numpy() == 1)
        & (customers["channel"].to_numpy() == SLEEPING_DOG_CHANNEL),
        days > LAPSED_DAYS,
        customers["orders_last_12m"].to_numpy() >= LOYAL_ORDERS,
        days >= LAPSING_DAYS,
    ]
    names = ["sleeping_dog", "lost_cause", "sure_thing", "persuadable"]
    return pd.Series(
        np.select(conditions, names, default="steady"),
        index=customers.index,
        name="segment",
    )


def true_uplift(customers: pd.DataFrame) -> FloatArray:
    """The true uplift of each customer: the effect of the contact on P(conversion)."""
    segments = assign_segments(customers)
    return segments.map(SEGMENT_UPLIFT).to_numpy(dtype=np.float64)


def baseline_probability(customers: pd.DataFrame) -> FloatArray:
    """Each customer's probability of converting without the contact."""
    logit = (
        BASELINE_INTERCEPT
        + BASELINE_RECENCY_COEF * customers["days_since_last_order"].to_numpy() / 100
        + BASELINE_ORDERS_COEF * np.log1p(customers["orders_last_12m"].to_numpy())
        + BASELINE_BASKET_COEF
        * np.log(customers["avg_basket"].to_numpy() / BASKET_MEDIAN)
        + BASELINE_VISITS_COEF * np.log1p(customers["site_visits_30d"].to_numpy())
    )
    sigmoid = 1.0 / (1.0 + np.exp(-logit))
    return np.asarray(
        BASELINE_FLOOR + (BASELINE_CEILING - BASELINE_FLOOR) * sigmoid, dtype=np.float64
    )


def assign_treatment(
    n_rows: int, treated_share: float, rng: np.random.Generator
) -> npt.NDArray[np.int64]:
    """A completely randomised treatment flag with exactly round(share x n) treated."""
    if not 0.0 < treated_share < 1.0:
        raise ContractError(f"treated_share must be in (0, 1), got {treated_share}.")
    n_treated = round(treated_share * n_rows)
    if not 0 < n_treated < n_rows:
        raise ContractError(
            f"treated_share {treated_share} leaves an empty arm with {n_rows} rows."
        )
    treatment = np.zeros(n_rows, dtype=np.int64)
    treatment[rng.permutation(n_rows)[:n_treated]] = 1
    return treatment


def make_campaign(
    n_rows: int = DEFAULT_ROWS,
    seed: int = DEFAULT_SEED,
    treated_share: float = DEFAULT_TREATED_SHARE,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The training frame (columns, treatment, conversion) and the truth frame, apart."""
    if n_rows < MIN_ROWS:
        raise ContractError(f"n_rows must be at least {MIN_ROWS}, got {n_rows}.")
    rng = np.random.default_rng(seed)
    customers = generate_customers(n_rows, rng)
    treatment = assign_treatment(n_rows, treated_share, rng)
    p0 = baseline_probability(customers)
    tau = true_uplift(customers)
    p1 = p0 + tau
    if p1.min() < 0.0 or p1.max() > 1.0:
        raise ContractError(
            "The settings give a probability outside [0, 1]; raise BASELINE_FLOOR "
            "above the largest harm or lower BASELINE_CEILING."
        )
    probability = np.where(treatment == 1, p1, p0)
    conversion = (rng.random(n_rows) < probability).astype(np.int64)
    campaign = customers.assign(treatment=treatment, conversion=conversion)
    truth = pd.DataFrame(
        {
            "customer_id": customers["customer_id"],
            "true_uplift": tau,
            "segment": assign_segments(customers),
        }
    )
    logger.info(
        "Synthetic campaign: %d rows, seed %d, %d treated, conversion %.4f, "
        "mean true uplift %.5f",
        n_rows,
        seed,
        int(treatment.sum()),
        float(conversion.mean()),
        float(tau.mean()),
    )
    return campaign, truth


def truth_path(path: Path) -> Path:
    """Where the true uplift of the campaign written to ``path`` goes."""
    return path.with_name(f"{path.stem}-truth{path.suffix}")


def check_format(path: Path) -> str:
    """The file format of ``path``, which must be CSV or Parquet."""
    suffix = path.suffix.lower()
    if suffix not in FORMATS:
        raise ContractError(f"Write CSV or Parquet, not {path.name!r}.")
    return suffix


def frame_bytes(frame: pd.DataFrame, suffix: str) -> bytes:
    """The bytes of ``frame`` written in the given format."""
    if suffix == ".csv":
        text = frame.to_csv(index=False, lineterminator="\n")
        return text.encode("utf-8")
    buffer = io.BytesIO()
    frame.to_parquet(buffer, index=False)
    return buffer.getvalue()


def estimate_file_bytes(n_rows: int, suffix: str, seed: int = DEFAULT_SEED) -> int:
    """A cautious estimate of the training file's size, from a small sample."""
    sample_rows = max(MIN_ROWS, min(n_rows, SIZE_ESTIMATE_ROWS))
    campaign, _ = make_campaign(sample_rows, seed)
    per_row = len(frame_bytes(campaign, suffix)) / sample_rows
    return math.ceil(per_row * n_rows * SIZE_MARGIN)


def write_campaign(
    campaign: pd.DataFrame, truth: pd.DataFrame, path: Path
) -> tuple[Path, Path]:
    """Write the training file to ``path`` and the true uplift next to it, apart."""
    suffix = check_format(path)
    leaked = sorted(set(campaign.columns) & {"true_uplift", "segment"})
    if leaked:
        raise ContractError(f"The training file must not hold {leaked}.")
    truth_file = truth_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(frame_bytes(campaign, suffix))
    truth_file.write_bytes(frame_bytes(truth, suffix))
    logger.info(
        "Wrote %s (%d bytes) and %s (%d bytes)",
        path,
        path.stat().st_size,
        truth_file,
        truth_file.stat().st_size,
    )
    return path, truth_file


def generate_to_file(
    path: Path,
    n_rows: int = DEFAULT_ROWS,
    seed: int = DEFAULT_SEED,
    treated_share: float = DEFAULT_TREATED_SHARE,
) -> tuple[Path, Path]:
    """Generate a campaign and write it, refusing a training file above the size cap."""
    suffix = check_format(path)
    estimate = estimate_file_bytes(n_rows, suffix, seed)
    if estimate > MAX_FILE_BYTES:
        raise ContractError(
            f"{n_rows} rows would write about {estimate / 1024**2:.0f} MB, above the "
            f"{MAX_FILE_BYTES / 1024**2:.0f} MB cap; ask for fewer rows."
        )
    campaign, truth = make_campaign(n_rows, seed, treated_share)
    return write_campaign(campaign, truth, path)


def main(argv: list[str] | None = None) -> int:
    """Parse the command line and write one synthetic campaign."""
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rows", type=int, default=DEFAULT_ROWS)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--treated-share", type=float, default=DEFAULT_TREATED_SHARE)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    generate_to_file(args.out, args.rows, args.seed, args.treated_share)
    return 0


if __name__ == "__main__":
    sys.exit(main())
