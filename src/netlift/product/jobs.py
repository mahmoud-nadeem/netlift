"""In-process campaign jobs: one background thread per campaign, kept in memory.

Enough for the demo: a restart forgets every campaign, and models never leave memory.
"""

from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from netlift.product.builtin import Campaign
from netlift.product.pipeline import CampaignResult, ProductSettings, run_campaign
from netlift.utils.errors import ContractError

logger = logging.getLogger(__name__)

Status = Literal["queued", "training", "ready", "failed"]
MAX_CAMPAIGNS = 20  # campaigns kept in memory; the oldest finished one goes first


@dataclass
class Job:
    """One campaign's state."""

    campaign_id: str
    name: str
    created_at: str
    status: Status = "queued"
    error: str | None = None
    result: CampaignResult | None = None
    done: threading.Event = field(default_factory=threading.Event)

    def to_dict(self) -> dict[str, Any]:
        """The status response."""
        return {
            "campaign_id": self.campaign_id,
            "name": self.name,
            "created_at": self.created_at,
            "status": self.status,
            "error": self.error,
            "timings_seconds": self.result.timings if self.result else None,
        }


class CampaignStore:
    """Start campaigns on background threads and look them up by id."""

    def __init__(self, settings: ProductSettings | None = None) -> None:
        """An empty store with the pipeline settings every campaign uses."""
        self.settings = settings or ProductSettings()
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def start(self, campaign: Campaign) -> Job:
        """Queue a campaign and train it on a background thread."""
        job = Job(
            campaign_id=str(uuid.uuid4()),
            name=campaign.name,
            created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        )
        with self._lock:
            self._evict()
            self._jobs[job.campaign_id] = job
        thread = threading.Thread(
            target=self._run, args=(job, campaign), name=f"campaign-{job.campaign_id}"
        )
        thread.daemon = True
        thread.start()
        return job

    def _run(self, job: Job, campaign: Campaign) -> None:
        """Train one campaign and record the outcome."""
        job.status = "training"
        try:
            job.result = run_campaign(campaign, self.settings)
            job.status = "ready"
        except Exception as error:  # a failed job reports its error, never crashes
            logger.exception("campaign %s failed", job.campaign_id)
            job.error = f"{type(error).__name__}: {error}"
            job.status = "failed"
        finally:
            job.done.set()

    def _evict(self) -> None:
        """Drop the oldest finished campaigns beyond the cap."""
        finished = [j for j in self._jobs.values() if j.done.is_set()]
        while len(self._jobs) >= MAX_CAMPAIGNS and finished:
            oldest = finished.pop(0)
            del self._jobs[oldest.campaign_id]

    def get(self, campaign_id: str) -> Job:
        """The job with this id, or ``KeyError``."""
        try:
            uuid.UUID(campaign_id, version=4)
        except ValueError as error:
            raise KeyError(campaign_id) from error
        with self._lock:
            return self._jobs[campaign_id]

    def ready(self, campaign_id: str) -> CampaignResult:
        """The trained result, or ``ContractError`` when it is not ready."""
        job = self.get(campaign_id)
        if job.status != "ready" or job.result is None:
            raise ContractError(f"Campaign {campaign_id} is {job.status}, not ready.")
        return job.result

    def wait(self, campaign_id: str, timeout: float) -> Job:
        """Block until the campaign finishes or the timeout passes (tests, scripts)."""
        job = self.get(campaign_id)
        job.done.wait(timeout)
        return job
