# 20. User manual

Owner: Mahmoud Nadeem. Drafted by Mahmoud, reviewed by the owner.

This manual covers three things: installing NetLift, running it with or without Docker Compose,
and using its two interfaces (the campaign planner website and the Streamlit dashboard). The
commands are the README's (#133), for Windows PowerShell. On macOS or Linux, paths use `/`, the
interpreter is `.venv/bin/python`, and environment variables are set with `export`, for example
`export MLFLOW_TRACKING_URI="sqlite:///mlflow.db"`.

**What you need:** Python 3.12, about 16 GB of RAM for the Criteo steps, about 0.5 GB of disk
for the data, and Docker Desktop for Compose.

## 20.1 Install

```powershell
git clone https://github.com/mahmoud-nadeem/netlift.git
cd netlift
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pip install -e .
.venv\Scripts\python scripts\verify_environment.py
```

Every check of `verify_environment.py` must pass.

## 20.2 Get the champion model (no training needed)

1. Download `netlift-champion.zip` from the
   [`champion-v1` release](https://github.com/mahmoud-nadeem/netlift/releases/tag/champion-v1).
   The release notes give its SHA-256.
2. Check it and unpack it:

   ```powershell
   (Get-FileHash netlift-champion.zip -Algorithm SHA256).Hash
   Expand-Archive netlift-champion.zip -DestinationPath artifacts
   ```

   The hash must match the release notes, and `artifacts\champion\manifest.json` must exist
   afterwards.

The model is shared under CC BY-NC-SA 4.0, for non-commercial use only, because it is derived
from the Criteo dataset. The zip holds no data rows.

## 20.3 Run with Docker Compose

```powershell
docker compose up --build                                # the API on :8000, the dashboard on :8501
$env:NETLIFT_CHAMPION = "1"; docker compose up --build   # the same, serving the champion
```

- Without `NETLIFT_CHAMPION`, the API serves the mock, and every page and response says so.
- With it, Compose mounts `artifacts\champion\` read-only. If the folder is missing, the API
  refuses to start, with a message naming the folder.
- Check that it is up: http://localhost:8000/health. `"mode": "live"` means the champion is
  loaded; `"mode": "mock"` means the mock.

Stop it with `Ctrl+C`, then `docker compose down`.

## 20.4 Run without Docker

In one terminal, the API (and the website at `/`):

```powershell
$env:NETLIFT_MODEL_DIR = "artifacts\champion"; .venv\Scripts\python -m uvicorn netlift.api.app:app --port 8000
```

Leave out `$env:NETLIFT_MODEL_DIR = ...` to run the mock. The interactive API documentation is at
http://127.0.0.1:8000/docs.

In a second terminal, the dashboard:

```powershell
$env:NETLIFT_API_URL = "http://127.0.0.1:8000"; .venv\Scripts\python -m streamlit run dashboard\app.py
```

It opens on http://localhost:8501. Start the API first.

## 20.5 The campaign planner website

Open http://localhost:8000/ (#139).

1. **Your campaign.** Choose a policy:
   - **Fixed budget** contacts the persuadable customers in order of score until the expected
     cost reaches the budget.
   - **Profit-maximising** contacts every persuadable customer whose expected profit is positive.
   - **Suppression only** contacts everyone except the customers the contact would push away.

   Enter the budget, the cost per contact, the offer cost per redemption and the margin per
   conversion. They are your assumptions; NetLift doesn't estimate them.
2. **Customers.** Upload a CSV with a `customer_id` column and the model's feature columns `f0`
   to `f11`, or press **Generate synthetic rows** for random demo rows. Demo rows are labelled as
   not real customers.
3. Press **Plan the campaign**. The page shows:
   - the customers contacted;
   - the expected incremental conversions, revenue, contact cost, offer cost, total cost and
     profit, each with its 95% interval;
   - the verdict counts;
   - a table with each customer's uplift, decile, recommendation, whether they are contacted,
     and the reason.

   The numbers are estimates from each customer's validation decile, not realised money; the page
   says so.
4. **Why "No action"?** Every row says why:
   - the decile's interval contains zero; or
   - the decile has too few control conversions, with the count and the minimum of 10.
5. Press **Download the target list (CSV)** for the contacted customers.
6. If the upload has a problem, the page names it, and nothing is scored:
   - a missing model column;
   - an empty, non-numeric or non-finite value, with its row number.

   Columns the model doesn't use are ignored, with a warning.

The other pages:
- **Model evidence:** the served model and the champion–challenger table, validation,
  preliminary.
- **How it works:** uplift, the four kinds of customer, and abstention, in plain language.
- **Team.**

## 20.6 The Streamlit dashboard

Open http://localhost:8501.

- **Campaign Planner:** upload a customer CSV or choose demo customers; set the cost per contact
  and the margin. The table shows each customer's uplift, recommendation and verdict; the detail
  view shows the decile's 95% interval and the expected profit. With the decision layer (#131),
  the fixed-budget target list can be downloaded.
- **Policy Comparison:** uplift, response-model and random targeting under one budget, with
  blanket contact as a reference. While the replay simulator is future work, this tab shows the
  API's labelled mock.
- **Model Evidence:** the served model's version, source and validation metrics with their
  intervals.
- **Monitoring:** the latest drift report. The PSI drift monitor (#143) runs from the command line
  and is not wired into the API yet, so this tab shows the API's labelled mock.

Both abstention verdicts show **No action**, each with its reason.

## 20.7 Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Every page shows "Mock mode" | The API has no champion. Unpack the zip into `artifacts\champion\` and set `NETLIFT_CHAMPION=1` (Compose) or `NETLIFT_MODEL_DIR` (without Docker). |
| The API refuses to start, naming a folder | `NETLIFT_MODEL_DIR` or `NETLIFT_CHAMPION` is set, but the folder has no `manifest.json`. Unpack the zip again. |
| The dashboard says it cannot reach the API | Start the API first, and check `NETLIFT_API_URL`. |
| An upload is refused | The message names the missing column, or every bad cell by row and column. |
