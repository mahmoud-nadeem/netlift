"""Time the golden path on both built-in campaigns and check the decision shares.

Prints the wall time of every phase, the share of contact, suppress and no-action
recommendations, and the report's summary sentence, for the simulated campaign
(1,000,000 rows) and Hillstrom (Mens E-Mail against No E-Mail, visit).

Sanity gate, on the simulated campaign only: if it recommends contacting almost everyone,
the script exits with status 1. Its truth is known, so that is a bug to fix, not a result
to record. Hillstrom is out of the demo for now; its shares are printed with an
explanation and never fail the script, because there the e-mail raised visits in every
decile (on 11 Dec 2026 every calibration interval was above zero), so "contact" for almost
everyone is what the data say, not a bug.

Usage::

    python scripts/time_golden_path.py
"""

from __future__ import annotations

import logging
import sys
import time

from netlift.product.builtin import hillstrom_campaign, simulated_campaign
from netlift.product.pipeline import run_campaign

logger = logging.getLogger("time_golden_path")

TARGET_SECONDS = 120.0  # the simulated campaign must train in under 2 minutes
MAX_CONTACT_SHARE = 0.90  # above this, "contact almost everyone" stops the script
GATED_CAMPAIGNS = ("simulated",)  # Hillstrom is out of the demo, so it is not gated


def main() -> int:
    """Run both campaigns, log their timings and shares, and apply the sanity gate."""
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    failed = False
    for load in (simulated_campaign, hillstrom_campaign):
        start = time.perf_counter()
        campaign = load()
        load_seconds = time.perf_counter() - start
        result = run_campaign(campaign)
        report = result.report
        logger.info("=== %s: %d rows", campaign.name, report["data"]["rows"])
        logger.info("load: %.2f s", load_seconds)
        for phase, seconds in result.timings.items():
            logger.info("%s: %.2f s", phase, seconds)
        logger.info("decision shares (holdout): %s", report["decisions"])
        logger.info("summary: %s", report["summary"])
        if campaign.name == "simulated" and result.timings["total"] > TARGET_SECONDS:
            logger.error(
                "simulated campaign took %.1f s, above the %.0f s target",
                result.timings["total"],
                TARGET_SECONDS,
            )
            failed = True
        contact = report["decisions"]["contact"]
        if contact > MAX_CONTACT_SHARE and campaign.name in GATED_CAMPAIGNS:
            logger.error(
                "%s recommends contacting %.0f%% of customers: a bug to fix, not a "
                "result to record",
                campaign.name,
                100 * contact,
            )
            failed = True
        elif contact > MAX_CONTACT_SHARE:
            logger.warning(
                "%s recommends contacting %.0f%% of customers. Not gated: the contact "
                "raised the outcome in every decile, so this is the data's answer; "
                "the campaign is out of the demo for now.",
                campaign.name,
                100 * contact,
            )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
