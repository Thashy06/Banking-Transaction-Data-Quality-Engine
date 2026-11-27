import tempfile
from pathlib import Path
from flask import Flask, jsonify, request
from app.db import get_connection, init_db
from app.validator import ingest_csv_batch, process_transaction

ALLOWED_STATUSES = ("active", "frozen", "closed")


def create_app(db_path: Path | None = None) -> Flask:
    app = Flask(__name__)

    if db_path is not None:
        init_db(db_path)

    def open_db():
        return get_connection(db_path) if db_path is not None else get_connection()

    @app.get("/health")
    def health():
        return jsonify({"status": "ok"}), 200

    @app.post("/accounts")
    def create_account():
        data = request.get_json(silent=True) or {}
        account_number = (data.get("account_number") or "").strip()
        holder_name = (data.get("holder_name") or "").strip()
        status = (data.get("status") or "active").strip().lower()
        balance = data.get("balance", 0.0)

        if not account_number or not holder_name:
            return jsonify({"error": "account_number and holder_name are required"}), 400

        if status not in ALLOWED_STATUSES:
            return jsonify({"error": f"Invalid status '{status}'"}), 400

        try:
            numeric_balance = float(balance)
        except (TypeError, ValueError):
            return jsonify({"error": "balance must be a valid number"}), 400

        if numeric_balance < 0:
            return jsonify({"error": "balance cannot be negative"}), 400

        conn = open_db()
        try:
            cur = conn.execute(
                """
                INSERT INTO accounts (account_number, holder_name, status, balance)
                VALUES (?, ?, ?, ?)
                """,
                (account_number, holder_name, status, round(numeric_balance, 2)),
            )
            conn.commit()
            return jsonify({
                "id": cur.lastrowid,
                "account_number": account_number,
                "holder_name": holder_name,
                "status": status,
                "balance": round(numeric_balance, 2),
            }), 201
        except Exception as exc:
            conn.rollback()
            if "UNIQUE constraint failed" in str(exc):
                return jsonify({"error": "account_number already exists"}), 409
            return jsonify({"error": str(exc)}), 400
        finally:
            conn.close()

    @app.post("/transactions")
    def create_transaction():
        data = request.get_json(silent=True) or {}
        account_number = data.get("account_number")
        tx_type = (data.get("tx_type") or "").strip().lower()
        amount = data.get("amount")

        conn = open_db()
        try:
            result = process_transaction(conn, account_number, tx_type, amount, source_name="api")
            conn.commit()
            status_code = result.pop("status_code", 200 if result.get("ok") else 400)
            return jsonify(result), status_code
        except Exception as exc:
            conn.rollback()
            return jsonify({"error": str(exc)}), 500
        finally:
            conn.close()

    @app.post("/ingest-csv")
    def ingest_csv():
        conn = open_db()
        tmp_path = None
        try:
            if "file" in request.files and request.files["file"].filename:
                uploaded = request.files["file"]
                suffix = Path(uploaded.filename).suffix or ".csv"
                with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                    uploaded.save(tmp.name)
                    tmp_path = Path(tmp.name)
                summary = ingest_csv_batch(conn, tmp_path)
                return jsonify(summary), 200

            data = request.get_json(silent=True) or {}
            csv_path_str = (data.get("csv_path") or "").strip()
            if not csv_path_str:
                return jsonify({"error": "Provide a multipart 'file' upload or JSON 'csv_path'"}), 400

            csv_path = Path(csv_path_str)
            if not csv_path.exists():
                return jsonify({"error": f"CSV file not found: {csv_path}"}), 404

            summary = ingest_csv_batch(conn, csv_path)
            return jsonify(summary), 200
        except Exception as exc:
            conn.rollback()
            return jsonify({"error": str(exc)}), 400
        finally:
            conn.close()
            if tmp_path and tmp_path.exists():
                tmp_path.unlink()

    @app.get("/quality-report")
    def quality_report():
        conn = open_db()
        try:
            reason_rows = conn.execute(
                """
                SELECT reason, COUNT(*) AS count
                FROM data_quality_logs
                GROUP BY reason
                ORDER BY count DESC, reason ASC
                """
            ).fetchall()

            recent_logs = conn.execute(
                """
                SELECT id, source_name, raw_record, reason, created_at
                FROM data_quality_logs
                ORDER BY id DESC
                LIMIT 20
                """
            ).fetchall()

            counts = conn.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM accounts) AS total_accounts,
                    (SELECT COUNT(*) FROM transactions) AS total_transactions,
                    (SELECT COUNT(*) FROM transactions WHERE flagged_high_value = 1) AS high_value_transactions,
                    (SELECT COUNT(*) FROM data_quality_logs) AS total_quarantined_logs
                """
            ).fetchone()

            return jsonify({
                "summary": dict(counts),
                "by_reason": [dict(r) for r in reason_rows],
                "recent_logs": [dict(r) for r in recent_logs],
            }), 200
        finally:
            conn.close()

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True, port=5000)