"""The two built-in campaigns: a real one (Hillstrom) and a simulated one with a known truth.

- ``hillstrom``: the Mens E-Mail arm against No E-Mail, outcome ``visit``. This is the
  pair the project used during the course (the Womens arm is dropped), so it is not
  chosen after seeing any result. Only pre-campaign columns become features;
  ``conversion`` and ``spend`` are outcomes and never enter.
- ``simulated``: the synthetic campaign generator's 1,000,000-row sample with seed 7,
  and its truth file. It is the demo's campaign; Hillstrom stays in the code but is not
  offered in the demo for now.

The simulated store also has a built-in next campaign list (``next_customer_list``):
new customers from the same generator with another seed, without treatment or outcome,
so the demo can score a list without an upload.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from netlift.data.loaders import HILLSTROM_CSV
from netlift.data.schema import check_hillstrom
from netlift.data.synthetic_campaign import generate_customers, make_campaign
from netlift.product.schema import ID_COLUMN, OUTCOME_COLUMN, TREATMENT_COLUMN
from netlift.utils.errors import ContractError

logger = logging.getLogger(__name__)

SIMULATED_ROWS = 1_000_000  # the demo sample: the size of a mid-size online store
SIMULATED_SEED = 7  # the generator's demo seed
NEXT_LIST_ROWS = 10_000  # customers in the simulated store's next campaign list
NEXT_LIST_SEED = 11  # not 7 (the campaign) and not 8 (used to choose LGBM_PARAMS)
NEXT_LIST_ID_PREFIX = "N"  # next-list ids (N0001...) never match campaign ids (C...)
HILLSTROM_TREATED = "Mens E-Mail"  # the course's comparison: Mens E-Mail ...
HILLSTROM_CONTROL = "No E-Mail"  # ... against No E-Mail
HILLSTROM_FEATURES = (
    "recency",
    "history_segment",
    "history",
    "mens",
    "womens",
    "zip_code",
    "newbie",
    "channel",
)
BUILTIN_NAMES = ("hillstrom", "simulated")
# What people read; the API keeps the names above.
CAMPAIGN_LABELS = {
    "simulated": "Sample campaign: online shoe store",
    "hillstrom": "Hillstrom e-mail campaign",
}


def campaign_label(name: str) -> str:
    """The display name of a campaign: a built-in's label, or "Your campaign"."""
    return CAMPAIGN_LABELS.get(name, "Your campaign")


@dataclass(frozen=True)
class Campaign:
    """A campaign ready for the pipeline, with its truth when it is simulated."""

    name: str
    dataset: str  # interface 1's dataset name, recorded in every metric fingerprint
    outcome_label: str  # what the outcome means, for the plain-language summary
    frame: pd.DataFrame
    truth: pd.DataFrame | None = None


def hillstrom_campaign(path: Path = HILLSTROM_CSV) -> Campaign:
    """Hillstrom's Mens E-Mail against No E-Mail, outcome visit."""
    if not path.exists():
        raise ContractError(
            f"The Hillstrom file is not at {path}; fetch it with "
            "src/netlift/data/download.py."
        )
    raw = pd.read_csv(path)
    check_hillstrom(raw)
    raw = raw.reset_index(drop=True)
    keep = raw["segment"].isin([HILLSTROM_TREATED, HILLSTROM_CONTROL])
    rows = raw[keep]
    frame = pd.DataFrame(
        {
            ID_COLUMN: [f"H{i:05d}" for i in rows.index],
            TREATMENT_COLUMN: (rows["segment"] == HILLSTROM_TREATED).astype("int64"),
            OUTCOME_COLUMN: rows["visit"].astype("int64"),
        }
    )
    for column in HILLSTROM_FEATURES:
        frame[column] = rows[column].to_numpy()
    logger.info(
        "hillstrom: %d of %d rows (%s against %s), outcome visit",
        len(frame),
        len(raw),
        HILLSTROM_TREATED,
        HILLSTROM_CONTROL,
    )
    return Campaign(
        "hillstrom", "hillstrom", "site visits", frame.reset_index(drop=True)
    )


def simulated_campaign(
    n_rows: int = SIMULATED_ROWS, seed: int = SIMULATED_SEED
) -> Campaign:
    """The generator's sample with its truth file."""
    training, truth = make_campaign(n_rows, seed)
    frame = training.rename(columns={"conversion": OUTCOME_COLUMN})
    return Campaign("simulated", "synthetic", "conversions", frame, truth)


def next_customer_list(
    campaign_name: str, n_rows: int = NEXT_LIST_ROWS, seed: int = NEXT_LIST_SEED
) -> pd.DataFrame:
    """The simulated store's next campaign list: new customers, features only."""
    if campaign_name != "simulated":
        raise ContractError(
            f"Only the simulated campaign has a built-in next list, not {campaign_name!r}."
        )
    customers = generate_customers(n_rows, np.random.default_rng(seed))
    width = len(str(n_rows))
    ids = [f"{NEXT_LIST_ID_PREFIX}{i:0{width}d}" for i in range(1, n_rows + 1)]
    return customers.assign(**{ID_COLUMN: ids}).reset_index(drop=True)


def builtin_campaign(name: str) -> Campaign:
    """One of the built-in campaigns by name."""
    if name == "hillstrom":
        return hillstrom_campaign()
    if name == "simulated":
        return simulated_campaign()
    raise ContractError(f"Unknown built-in campaign {name!r}; use {BUILTIN_NAMES}.")
