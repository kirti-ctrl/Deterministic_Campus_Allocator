# Deterministic Campus Resource Allocation Agent

A Streamlit campus scheduling app backed by SQLite. Allocation uses only explicit Python rules: resource category, capacity, required facilities, time conflicts, configured request priority, then capacity and resource ID. No LLM, probabilistic model, or external AI service is used.

## Requirements

- Python 3.11 or newer
- pip

## Install and run (Windows PowerShell)

```powershell
cd "C:\Users\KIRTI\Desktop\Deterministic agent\DeterministicCampusAllocator"
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m streamlit run app.py
```

If PowerShell blocks activation, use the interpreter directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m streamlit run app.py
```

The app creates `database.db` in this folder on first start and inserts the sample inventory idempotently. Bookings and decision explanations remain local in SQLite. To use another database file, set `CAMPUS_ALLOCATOR_DB` to its path before starting Streamlit.

## Allocation behavior

- A booking request is validated before it is stored.
- Immediate requests are evaluated and confirmed or rejected within a `BEGIN IMMEDIATE` transaction.
- Requests submitted to the queue are processed by configured priority rank, then booking ID.
- Eligible resources are ordered by smallest sufficient capacity, then lowest resource ID.
- Time intervals use half-open overlap semantics, so a booking ending at 10:00 does not conflict with one starting at 10:00.
- Both the Python transaction and SQLite triggers prevent overlapping confirmed bookings.
- Every processed decision records its outcome, explanation, passed/failed rules, and request details.
- Rejections include suitable busy resources and same-day alternative slots when possible.

## Project files

- `app.py` — Streamlit dashboard, resource management, booking workflows, and reports
- `agent.py`, `allocator.py`, `rules.py` — deterministic allocation facade and rule engine
- `database.py`, `schema.sql`, `seed_data.py` — SQLite schema, transactions, and sample inventory
- `reports.py` — Pandas report summaries and resource utilization
- `config.json` — categories, priority order, business hours, and alternatives limit
- `tests/test_allocator.py` — focused allocation and conflict test scenarios
