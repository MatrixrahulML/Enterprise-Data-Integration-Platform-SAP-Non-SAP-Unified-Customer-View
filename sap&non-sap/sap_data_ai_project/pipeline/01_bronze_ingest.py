"""
BRONZE LAYER — raw ingestion.

Rule for this layer: NO business logic, NO joins, NO renaming.
Every source lands as-is, with only two additions:
  - _ingested_at   : when we pulled it (audit trail)
  - _source_system : where it came from (lineage)

This mirrors what a Fabric pipeline / ADF copy activity does when landing
data into OneLake before any transformation — and "why keep raw data
untouched" is a common interview question: replay-ability. If a Silver
transformation rule turns out wrong, you re-run Silver from Bronze without
re-pulling from SAP/CRM/etc.
"""

import json
import sqlite3
import pandas as pd
from datetime import datetime, timezone

DATA_DIR = "/Users/macbook/Downloads/sap&non-sap/sap_data_ai_project/data"
DB_PATH = "/Users/macbook/Downloads/sap&non-sap/sap_data_ai_project/warehouse.db"

INGESTED_AT = datetime.now(timezone.utc).isoformat()


def _stamp(df: pd.DataFrame, source_system: str) -> pd.DataFrame:
    df = df.copy()
    df["_ingested_at"] = INGESTED_AT
    df["_source_system"] = source_system
    return df


def load_csv_sources(conn: sqlite3.Connection):
    sources = {
        "bronze_sap_kna1":  ("SAP_KNA1_customer_master.csv", "SAP_ECC"),
        "bronze_sap_mara":  ("SAP_MARA_material_master.csv", "SAP_ECC"),
        "bronze_sap_vbak":  ("SAP_VBAK_sales_header.csv", "SAP_ECC"),
        "bronze_sap_vbap":  ("SAP_VBAP_sales_items.csv", "SAP_ECC"),
        "bronze_crm":       ("CRM_interactions.csv", "CRM_EXPORT"),
        "bronze_inventory": ("inventory_postgres.csv", "INVENTORY_POSTGRES"),
        "bronze_web":       ("web_activity_mysql.csv", "WEB_MYSQL"),
    }
    for table_name, (filename, source_system) in sources.items():
        df = pd.read_csv(f"{DATA_DIR}/{filename}", dtype=str)  # everything as string in Bronze on purpose
        df = _stamp(df, source_system)
        df.to_sql(table_name, conn, if_exists="replace", index=False)
        print(f"  loaded {table_name:<22} {len(df):>6} rows  <- {filename}")


def load_payments_json(conn: sqlite3.Connection):
    """
    Payments is nested JSON (REST API shape) — Bronze still doesn't flatten
    it. We store the raw record as a JSON string column plus the handful of
    top-level fields we need to know it landed correctly. Flattening
    metadata.sap_customer happens in Silver, not here.
    """
    with open(f"{DATA_DIR}/payments_api.json") as f:
        records = json.load(f)

    rows = []
    for r in records:
        rows.append({
            "id": r["id"],
            "amount": r["amount"],
            "currency": r["currency"],
            "status": r["status"],
            "payment_method_type": r["payment_method_type"],
            "created": r["created"],
            "raw_json": json.dumps(r),  # full payload preserved untouched
        })
    df = pd.DataFrame(rows)
    df = _stamp(df, "PAYMENTS_REST_API")
    df.to_sql("bronze_payments", conn, if_exists="replace", index=False)
    print(f"  loaded bronze_payments          {len(df):>6} rows  <- payments_api.json")


def run():
    print("BRONZE: raw ingestion (no transformation)")
    conn = sqlite3.connect(DB_PATH)
    load_csv_sources(conn)
    load_payments_json(conn)
    conn.commit()
    conn.close()
    print(f"Bronze complete -> {DB_PATH}\n")


if __name__ == "__main__":
    run()
