# Banking Transaction & Data Quality Engine

A Python, Flask, and SQLite backend service that validates banking transactions, enforces account and balance rules, flags high-value activity ($\ge \$10,000$), quarantines invalid or duplicate CSV batch rows into an audit log, and exposes a REST API with data quality reporting.

## Project Structure

```text
Banking Transaction Quality Engine/
├── app/
│   ├── __init__.py
│   ├── db.py           # SQLite connection helper and schema initializer
│   ├── routes.py       # Flask REST API endpoints
│   ├── schema.sql      # Database tables and constraints
│   └── validator.py    # Transaction validation, high-value flagging, and CSV ingestion
├── data/
│   └── banking.db      # SQLite database (created on initialization)
├── tests/
│   └── test_engine.py  # Automated pytest test suite
├── .gitignore
├── README.md
└── requirements.txt
```

## Setup & Installation

1. Install dependencies:
   ```bash
   python3 -m pip install -r requirements.txt
   ```

2. Initialize the SQLite database:
   ```bash
   python3 -c "from app.db import init_db; init_db(); print('DB initialized')"
   ```

## Running the API

Start the Flask server:

```bash
python3 -m app.routes
```

The server runs on `http://127.0.0.1:5000`.

## API Endpoints

* `GET /health` — Health check endpoint.
* `POST /accounts` — Create an account (`account_number`, `holder_name`, optional `status` and `balance`).
* `POST /transactions` — Validate and process a `deposit` or `withdrawal`, updating account balances and flagging transactions $\ge \$10,000$.
* `POST /ingest-csv` — Ingest a batch CSV file (via multipart `file` upload or JSON `csv_path`), processing valid rows and quarantining invalid or duplicate rows into `data_quality_logs`.
* `GET /quality-report` — View summary counts, rejection counts grouped by reason, and recent quarantined records.

## Running Tests

```bash
python3 -m pytest -v
```