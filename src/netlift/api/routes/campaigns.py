"""Campaign endpoints of the golden path: start, status, report, score and plan.

The simulated campaign also scores its built-in next campaign list (``/next-list``),
so the demo needs no upload.
"""

from __future__ import annotations

from typing import Any, Literal, NoReturn

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from netlift.product.builtin import (
    BUILTIN_NAMES,
    Campaign,
    builtin_campaign,
    next_customer_list,
)
from netlift.product.jobs import CampaignStore
from netlift.product.plan import PlanRequest, make_plan, score_customers
from netlift.product.schema import MAX_ROWS, UploadError, read_csv, validate_campaign
from netlift.utils.errors import ContractError

router = APIRouter(prefix="/campaigns", tags=["campaigns"])

MAX_BODY_BYTES = 20 * 1024**2  # largest upload accepted, for now
CSV_TYPES = ("text/csv", "application/csv")  # accepted content types


class PlanBody(BaseModel):
    """The user's campaign economics."""

    cost_per_contact: float = Field(ge=0)
    margin: float = Field(gt=0)
    offer_cost: float = Field(default=0.0, ge=0)
    budget: float | None = Field(default=None, ge=0)
    mode: Literal["profit_maximising", "fixed_budget"] = "profit_maximising"


def store_of(request: Request) -> CampaignStore:
    """The app's campaign store."""
    store: CampaignStore = request.app.state.campaign_store
    return store


def refuse(status: int, message: str, problems: list[str] | None = None) -> NoReturn:
    """Raise an HTTP error with every problem listed."""
    details = [{"problem": p} for p in problems] if problems else None
    raise HTTPException(status, detail={"message": message, "details": details})


async def csv_body(request: Request) -> bytes:
    """The request's CSV body, after the content-type and size checks."""
    content_type = request.headers.get("content-type", "").split(";")[0].strip()
    if content_type.lower() not in CSV_TYPES:
        refuse(415, f"Send the file as text/csv, not {content_type or 'nothing'}.")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        refuse(413, f"The file is larger than {MAX_BODY_BYTES // 1024**2} MB.")
    body = await request.body()
    if len(body) > MAX_BODY_BYTES:
        refuse(413, f"The file is larger than {MAX_BODY_BYTES // 1024**2} MB.")
    return body


def job_or_404(store: CampaignStore, campaign_id: str) -> Any:
    """The job, or a 404 for an unknown or malformed id."""
    try:
        return store.get(campaign_id)
    except KeyError:
        refuse(404, f"No campaign {campaign_id}.")


@router.post("", status_code=202, summary="Start a campaign from an uploaded CSV")
async def start_upload(request: Request) -> dict[str, Any]:
    """Train on a CSV with customer_id, treatment, outcome and any feature columns."""
    body = await csv_body(request)
    try:
        frame = read_csv(body)
    except UploadError as error:
        refuse(422, "The campaign file cannot be used.", error.problems)
    if len(frame) > MAX_ROWS:
        refuse(413, f"{len(frame)} rows; at most {MAX_ROWS} are accepted.")
    try:
        validate_campaign(frame)
    except UploadError as error:
        refuse(422, "The campaign file cannot be used.", error.problems)
    campaign = Campaign("upload", "campaign", "the outcome", frame)
    return store_of(request).start(campaign).to_dict()


@router.post("/builtin/{name}", status_code=202, summary="Start a built-in campaign")
def start_builtin(name: str, request: Request) -> dict[str, Any]:
    """Train the real (hillstrom) or the simulated campaign."""
    if name not in BUILTIN_NAMES:
        refuse(404, f"No built-in campaign {name!r}; use one of {list(BUILTIN_NAMES)}.")
    try:
        campaign = builtin_campaign(name)
    except ContractError as error:
        refuse(503, str(error))
    return store_of(request).start(campaign).to_dict()


@router.get("/{campaign_id}", summary="A campaign's status")
def status(campaign_id: str, request: Request) -> dict[str, Any]:
    """Queued, training, ready or failed, with the phase timings once trained."""
    result: dict[str, Any] = job_or_404(store_of(request), campaign_id).to_dict()
    return result


@router.get("/{campaign_id}/report", summary="A trained campaign's report")
def report(campaign_id: str, request: Request) -> dict[str, Any]:
    """Summary, metrics with intervals, deciles with verdicts, decisions and truth."""
    job = job_or_404(store_of(request), campaign_id)
    if job.status != "ready":
        refuse(409, f"Campaign {campaign_id} is {job.status}, not ready.")
    result: dict[str, Any] = job.result.report
    return result


@router.post("/{campaign_id}/score", summary="Score a new customer list")
async def score(campaign_id: str, request: Request) -> dict[str, Any]:
    """Uplift, decile, recommendation and reason for each customer in a CSV."""
    job = job_or_404(store_of(request), campaign_id)
    if job.status != "ready":
        refuse(409, f"Campaign {campaign_id} is {job.status}, not ready.")
    body = await csv_body(request)
    try:
        frame = read_csv(body)
        if len(frame) > MAX_ROWS:
            raise UploadError([f"{len(frame)} rows; at most {MAX_ROWS} are accepted"])
        scored = score_customers(job.result, frame)
    except UploadError as error:
        refuse(422, "The customer list cannot be scored.", error.problems)
    return {"customers": scored.to_dict(orient="records")}


@router.get("/{campaign_id}/next-list", summary="Score the built-in next list")
def next_list(campaign_id: str, request: Request) -> dict[str, Any]:
    """The simulated store's next campaign list, scored: no upload needed."""
    job = job_or_404(store_of(request), campaign_id)
    if job.status != "ready":
        refuse(409, f"Campaign {campaign_id} is {job.status}, not ready.")
    try:
        frame = next_customer_list(job.result.campaign.name)
    except ContractError as error:
        refuse(404, str(error))
    scored = score_customers(job.result, frame)
    return {"customers": scored.to_dict(orient="records")}


@router.post("/{campaign_id}/plan", summary="Plan a campaign budget")
def plan(campaign_id: str, body: PlanBody, request: Request) -> dict[str, Any]:
    """Contacts, expected profit with its interval, and the break-even uplift."""
    job = job_or_404(store_of(request), campaign_id)
    if job.status != "ready":
        refuse(409, f"Campaign {campaign_id} is {job.status}, not ready.")
    if body.mode == "fixed_budget" and body.budget is None:
        refuse(422, "fixed_budget needs a budget.")
    return make_plan(job.result, PlanRequest(**body.model_dump()))
