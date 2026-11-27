import csv
import json
from pathlib import Path
from typing import Any, Dict

HIGH_VALUE_THRESHOLD = 10000.0


def log_quality_issue(conn, source_name: str, raw_record: Any, reason: str) -> None:
    record_str = raw_record if isinstance(raw_record, str) else json.dumps(raw_record)
    conn.execute(
        """
        INSERT INTO data_quality_logs (source_name, raw_record, reason)
        VALUES (?, ?, ?)
        """,
        (source_name, record_str, reason),
    )


def process_transaction(
    conn,
    account_number: str,
    tx_type: str,
    amount: Any,
    source_name: str = "api",
) -> Dict[str, Any]:
    raw_payload = {
        "account_number": account_number,
        "tx_type": tx_type,
        "amount": amount,
    }

    if not account_number or not isinstance(account_number, str):
        reason = "Missing or invalid account_number"
        log_quality_issue(conn, source_name, raw_payload, reason)
        return {"ok": False, "error": reason, "status_code": 400}

    if tx_type not in ("deposit", "withdrawal"):
        reason = f"Invalid transaction type: {tx_type}"
        log_quality_issue(conn, source_name, raw_payload, reason)
        return {"ok": False, "error": reason, "status_code": 400}

    try:
        numeric_amount = float(amount)
    except (TypeError, ValueError):
        reason = f"Non-numeric amount: {amount}"
        log_quality_issue(conn, source_name, raw_payload, reason)
        return {"ok": False, "error": reason, "status_code": 400}

    if numeric_amount <= 0:
        reason = "Amount must be greater than zero"
        log_quality_issue(conn, source_name, raw_payload, reason)
        return {"ok": False, "error": reason, "status_code": 400}

    account = conn.execute(
        "SELECT id, status, balance FROM accounts WHERE account_number = ?",
        (account_number.strip(),),
    ).fetchone()

    if account is None:
        reason = f"Account not found: {account_number}"
        log_quality_issue(conn, source_name, raw_payload, reason)
        return {"ok": False, "error": reason, "status_code": 404}

    if account["status"] != "active":
        reason = f"Account status is '{account['status']}' (must be active)"
        log_quality_issue(conn, source_name, raw_payload, reason)
        return {"ok": False, "error": reason, "status_code": 403}

    current_balance = float(account["balance"])
    if tx_type == "withdrawal" and numeric_amount > current_balance:
        reason = f"Insufficient funds: balance {current_balance:.2f}, requested {numeric_amount:.2f}"
        log_quality_issue(conn, source_name, raw_payload, reason)
        return {"ok": False, "error": reason, "status_code": 400}

    new_balance = (
        current_balance + numeric_amount
        if tx_type == "deposit"
        else current_balance - numeric_amount
    )
    flagged = 1 if numeric_amount >= HIGH_VALUE_THRESHOLD else 0

    conn.execute(
        "UPDATE accounts SET balance = ? WHERE id = ?",
        (round(new_balance, 2), account["id"]),
    )
    cur = conn.execute(
        """
        INSERT INTO transactions (account_id, tx_type, amount, flagged_high_value)
        VALUES (?, ?, ?, ?)
        """,
        (account["id"], tx_type, round(numeric_amount, 2), flagged),
    )

    return {
        "ok": True,
        "transaction_id": cur.lastrowid,
        "account_number": account_number.strip(),
        "tx_type": tx_type,
        "amount": round(numeric_amount, 2),
        "new_balance": round(new_balance, 2),
        "flagged_high_value": bool(flagged),
        "status_code": 201,
    }


def ingest_csv_batch(conn, csv_path: Path) -> Dict[str, Any]:
    processed = 0
    quarantined = 0
    seen_rows = set()
    source_name = f"csv:{Path(csv_path).name}"

    with open(csv_path, mode="r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row_num, row in enumerate(reader, start=2):
            row_signature = (
                (row.get("account_number") or "").strip(),
                (row.get("tx_type") or "").strip(),
                (row.get("amount") or "").strip(),
                (row.get("reference_id") or "").strip(),
            )
            if row_signature in seen_rows:
                log_quality_issue(
                    conn,
                    source_name,
                    dict(row),
                    f"Duplicate record in batch at row {row_num}",
                )
                quarantined += 1
                continue
            seen_rows.add(row_signature)

            result = process_transaction(
                conn,
                account_number=(row.get("account_number") or "").strip(),
                tx_type=(row.get("tx_type") or "").strip().lower(),
                amount=row.get("amount"),
                source_name=source_name,
            )
            if result["ok"]:
                processed += 1
            else:
                quarantined += 1

    conn.commit()
    return {
        "source": source_name,
        "processed": processed,
        "quarantined": quarantined,
    }