import csv
import pytest
from app.routes import create_app


@pytest.fixture()
def client(tmp_path):
    db_file = tmp_path / "test_banking.db"
    flask_app = create_app(db_path=db_file)
    flask_app.config["TESTING"] = True
    with flask_app.test_client() as test_client:
        yield test_client


def test_account_creation_and_deposit_flag(client):
    res = client.post(
        "/accounts",
        json={"account_number": "ACC-1001", "holder_name": "Alex Rivera", "balance": 500.0},
    )
    assert res.status_code == 201

    tx = client.post(
        "/transactions",
        json={"account_number": "ACC-1001", "tx_type": "deposit", "amount": 12000},
    )
    assert tx.status_code == 201
    body = tx.get_json()
    assert body["new_balance"] == 12500.0
    assert body["flagged_high_value"] is True


def test_overdraft_and_frozen_account_quarantined(client):
    client.post(
        "/accounts",
        json={"account_number": "ACC-1002", "holder_name": "Samira Patel", "balance": 100.0},
    )
    client.post(
        "/accounts",
        json={"account_number": "ACC-1003", "holder_name": "Liam Chen", "status": "frozen", "balance": 1000.0},
    )

    overdraft = client.post(
        "/transactions",
        json={"account_number": "ACC-1002", "tx_type": "withdrawal", "amount": 250.0},
    )
    assert overdraft.status_code == 400

    frozen_tx = client.post(
        "/transactions",
        json={"account_number": "ACC-1003", "tx_type": "deposit", "amount": 50.0},
    )
    assert frozen_tx.status_code == 403

    report = client.get("/quality-report").get_json()
    assert report["summary"]["total_quarantined_logs"] == 2


def test_ingest_csv_batch_separates_valid_and_bad_rows(client, tmp_path):
    client.post(
        "/accounts",
        json={"account_number": "ACC-2001", "holder_name": "Nadia Roy", "balance": 1000.0},
    )

    csv_file = tmp_path / "batch.csv"
    with open(csv_file, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["account_number", "tx_type", "amount", "reference_id"])
        writer.writeheader()
        writer.writerow({"account_number": "ACC-2001", "tx_type": "withdrawal", "amount": "200.0", "reference_id": "R1"})
        writer.writerow({"account_number": "ACC-2001", "tx_type": "withdrawal", "amount": "200.0", "reference_id": "R1"})
        writer.writerow({"account_number": "ACC-9999", "tx_type": "deposit", "amount": "50.0", "reference_id": "R2"})

    res = client.post("/ingest-csv", json={"csv_path": str(csv_file)})
    assert res.status_code == 200
    data = res.get_json()
    assert data["processed"] == 1
    assert data["quarantined"] == 2
    