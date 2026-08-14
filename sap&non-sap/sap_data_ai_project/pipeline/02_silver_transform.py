"""
SILVER LAYER — cleaned, typed, conformed.

Every transformation here maps directly to a row in the schema mapping
table in DATA_MODEL_DESIGN.md. Comments reference which mismatch is being
resolved so the code stays traceable back to the design doc.
"""

import json
import sqlite3
import pandas as pd
from datetime import datetime

DB_PATH = "/Users/macbook/Downloads/sap&non-sap/sap_data_ai_project/warehouse.db"


def _read(conn, table):
    return pd.read_sql(f"SELECT * FROM {table}", conn)


# ---------------------------------------------------------------
# Date normalization — 4 different formats -> single ISO date
# ---------------------------------------------------------------
def sap_date_to_iso(s):
    """SAP stores dates as YYYYMMDD strings."""
    if pd.isna(s) or s == "":
        return None
    return datetime.strptime(s, "%Y%m%d").date().isoformat()

def us_date_to_iso(s):
    """CRM export uses US MM/DD/YYYY."""
    if pd.isna(s) or s == "":
        return None
    return datetime.strptime(s, "%m/%d/%Y").date().isoformat()

def iso_ts_to_date(s):
    """Web activity already ISO 8601 timestamp -> just take the date part."""
    if pd.isna(s) or s == "":
        return None
    return datetime.fromisoformat(s).date().isoformat()

def epoch_to_iso(ts):
    """Payments API uses Unix epoch seconds."""
    if pd.isna(ts):
        return None
    return datetime.fromtimestamp(int(ts)).date().isoformat()


# ---------------------------------------------------------------
# dim_customer  (from SAP KNA1 — the source of truth for identity)
# ---------------------------------------------------------------
def build_dim_customer(conn):
    kna1 = _read(conn, "bronze_sap_kna1")
    dim = pd.DataFrame({
        "customer_key":     range(1, len(kna1) + 1),      # surrogate key
        "sap_customer_id":  kna1["KUNNR"],
        "customer_name":    kna1["NAME1"],
        "country":          kna1["LAND1"],
        "city":             kna1["ORT01"],
        "industry":         kna1["BRSCH"],
        "customer_type":    kna1["KTOKD"].map({"0001": "Company", "0002": "Individual"}),
        "created_date":     kna1["ERDAT"].apply(sap_date_to_iso),
    })
    dim.to_sql("dim_customer", conn, if_exists="replace", index=False)
    print(f"  dim_customer            {len(dim):>6} rows")
    return dim


# ---------------------------------------------------------------
# bridge_customer_crosswalk — resolves the 4-different-ID problem
# ---------------------------------------------------------------
def build_customer_crosswalk(conn, dim_customer):
    """
    Central reconciliation table. Every non-SAP source's customer
    identifier gets mapped here to customer_key. Downstream Gold tables
    join through THIS table, never directly against raw source IDs.
    """
    sap_lookup = dim_customer.set_index("sap_customer_id")["customer_key"].to_dict()

    crm = _read(conn, "bronze_crm")
    crm_map = crm[["crm_customer_id", "sap_customer_ref"]].drop_duplicates()
    crm_map["customer_key"] = crm_map["sap_customer_ref"].map(sap_lookup)
    crm_map["source_system"] = "CRM_EXPORT"
    crm_map["source_customer_id"] = crm_map["crm_customer_id"]
    crm_map["match_method"] = "direct_crosswalk_field"

    web = _read(conn, "bronze_web")
    web_known = web[web["matchedSapCustomer"].notna()][["matchedSapCustomer"]].drop_duplicates()
    web_known["customer_key"] = web_known["matchedSapCustomer"].map(sap_lookup)
    web_known["source_system"] = "WEB_MYSQL"
    web_known["source_customer_id"] = web_known["matchedSapCustomer"]
    web_known["match_method"] = "direct_id_match"

    bridge = pd.concat([
        crm_map[["source_system", "source_customer_id", "customer_key", "match_method"]],
        web_known[["source_system", "source_customer_id", "customer_key", "match_method"]],
    ], ignore_index=True)
    bridge = bridge.dropna(subset=["customer_key"])
    bridge["customer_key"] = bridge["customer_key"].astype(int)
    bridge.insert(0, "crosswalk_id", range(1, len(bridge) + 1))

    bridge.to_sql("bridge_customer_crosswalk", conn, if_exists="replace", index=False)
    unmatched_web = web["matchedSapCustomer"].isna().sum()
    print(f"  bridge_customer_crosswalk {len(bridge):>6} rows  "
          f"({unmatched_web} web sessions remain unmatched — kept as anonymous, not dropped)")
    return bridge


# ---------------------------------------------------------------
# dim_material (from SAP MARA)
# ---------------------------------------------------------------
def build_dim_material(conn):
    mara = _read(conn, "bronze_sap_mara")
    dim = pd.DataFrame({
        "material_key":   range(1, len(mara) + 1),
        "sap_material_id": mara["MATNR"],
        "description":     mara["MAKTX"],
        "material_group":  mara["MATKL"],
        "material_type":   mara["MTART"].map({
            "FERT": "Finished Good", "HAWA": "Trading Good", "ROH": "Raw Material"
        }),
        "base_uom":        mara["MEINS"],
        "standard_price":  mara["STDPR"].astype(float),
    })
    dim.to_sql("dim_material", conn, if_exists="replace", index=False)
    print(f"  dim_material            {len(dim):>6} rows")
    return dim


# ---------------------------------------------------------------
# fact_sales (SAP VBAK + VBAP, joined and conformed)
# ---------------------------------------------------------------
def build_fact_sales(conn, dim_customer, dim_material):
    vbak = _read(conn, "bronze_sap_vbak")
    vbap = _read(conn, "bronze_sap_vbap")

    sap_cust_lookup = dim_customer.set_index("sap_customer_id")["customer_key"].to_dict()
    sap_mat_lookup = dim_material.set_index("sap_material_id")["material_key"].to_dict()

    merged = vbap.merge(vbak, on="VBELN", suffixes=("_item", "_hdr"))
    fact = pd.DataFrame({
        "sales_fact_key": range(1, len(merged) + 1),
        "sap_order_id":    merged["VBELN"],
        "line_item_no":    merged["POSNR"],
        "customer_key":    merged["KUNNR"].map(sap_cust_lookup),
        "material_key":    merged["MATNR"].map(sap_mat_lookup),
        "order_date":      merged["ERDAT"].apply(sap_date_to_iso),
        "order_type":      merged["AUART"],
        "sales_org":       merged["VKORG"],
        "quantity":        merged["KWMENG"].astype(float),
        "net_value":       merged["NETWR_item"].astype(float),
        "currency":        merged["WAERK"],
        "order_status":    merged["GBSTK"],
        "is_rejected":     merged["ABGRU"].fillna("").astype(str).str.len() > 0,
    })
    fact.to_sql("fact_sales", conn, if_exists="replace", index=False)
    unmatched = fact["customer_key"].isna().sum()
    print(f"  fact_sales              {len(fact):>6} rows  ({unmatched} unmatched customer refs)")
    return fact


# ---------------------------------------------------------------
# fact_payment (JSON flattening happens here, not in Bronze)
# ---------------------------------------------------------------
def build_fact_payment(conn, dim_customer):
    raw = _read(conn, "bronze_payments")
    sap_cust_lookup = dim_customer.set_index("sap_customer_id")["customer_key"].to_dict()

    parsed = raw["raw_json"].apply(json.loads)
    sap_customer_ref = parsed.apply(lambda r: r["metadata"].get("sap_customer"))
    sap_order_ref = parsed.apply(lambda r: r["metadata"].get("sap_sales_doc"))

    fact = pd.DataFrame({
        "payment_fact_key": range(1, len(raw) + 1),
        "payment_id":        raw["id"],
        "customer_key":      sap_customer_ref.map(sap_cust_lookup),
        "sap_order_id":      sap_order_ref,
        "amount_usd":        raw["amount"].astype(float) / 100.0,   # cents -> dollars, mismatch resolved
        "currency":          raw["currency"].str.upper(),
        "status":            raw["status"],
        "payment_method":    raw["payment_method_type"],
        "payment_date":      raw["created"].apply(epoch_to_iso),
    })
    fact.to_sql("fact_payment", conn, if_exists="replace", index=False)
    print(f"  fact_payment            {len(fact):>6} rows")
    return fact


# ---------------------------------------------------------------
# fact_web_session (customer_key nullable — anonymous sessions kept)
# ---------------------------------------------------------------
def build_fact_web_session(conn, bridge):
    web = _read(conn, "bronze_web")
    web_bridge = bridge[bridge["source_system"] == "WEB_MYSQL"].set_index("source_customer_id")["customer_key"].to_dict()

    fact = pd.DataFrame({
        "web_fact_key":   range(1, len(web) + 1),
        "session_id":      web["sessionId"],
        "customer_key":    web["matchedSapCustomer"].map(web_bridge),  # NaN kept, not dropped
        "session_date":    web["eventTimestamp"].apply(iso_ts_to_date),
        "landing_page":    web["landingPage"],
        "device":          web["device"],
        "page_views":      web["pageViews"].astype(int),
        "duration_sec":    web["sessionDurationSec"].astype(int),
        "converted":       web["converted"].astype(str).str.lower().map({"true": 1, "1": 1, "1.0": 1}).fillna(0).astype(int),
    })
    fact.to_sql("fact_web_session", conn, if_exists="replace", index=False)
    anon = fact["customer_key"].isna().sum()
    print(f"  fact_web_session        {len(fact):>6} rows  ({anon} anonymous, kept intentionally)")
    return fact


# ---------------------------------------------------------------
# fact_inventory_snapshot
# ---------------------------------------------------------------
def build_fact_inventory(conn, dim_material):
    inv = _read(conn, "bronze_inventory")
    mat_lookup = dim_material.set_index("sap_material_id")["material_key"].to_dict()

    fact = pd.DataFrame({
        "inventory_fact_key": range(1, len(inv) + 1),
        "material_key":        inv["sku"].map(mat_lookup),
        "warehouse_code":      inv["warehouse_code"],
        "warehouse_location":  inv["warehouse_location"],
        "qty_on_hand":         inv["qty_on_hand"].astype(int),
        "qty_reserved":        inv["qty_reserved"].astype(int),
        "reorder_point":       inv["reorder_point"].astype(int),
        "stock_status":        inv["stock_status"],
        "snapshot_date":       inv["last_stock_check"].apply(iso_ts_to_date),
    })
    fact.to_sql("fact_inventory_snapshot", conn, if_exists="replace", index=False)
    print(f"  fact_inventory_snapshot {len(fact):>6} rows")
    return fact


# ---------------------------------------------------------------
# silver_crm (conformed, deduped, typed CRM interactions)
# ---------------------------------------------------------------
def build_silver_crm(conn, bridge):
    crm = _read(conn, "bronze_crm")
    crm_bridge = bridge[bridge["source_system"] == "CRM_EXPORT"].set_index("source_customer_id")["customer_key"].to_dict()

    silver = pd.DataFrame({
        "crm_fact_key":     range(1, len(crm) + 1),
        "customer_key":      crm["crm_customer_id"].map(crm_bridge),
        "interaction_date":  crm["interaction_date"].apply(us_date_to_iso),
        "lead_source":       crm["lead_source"],
        "pipeline_stage":    crm["pipeline_stage"],
        "deal_value_usd":    pd.to_numeric(crm["deal_value_usd"], errors="coerce"),  # nulls kept as null, not zero-filled
        "account_owner":     crm["account_owner"],
    })
    silver.to_sql("silver_crm", conn, if_exists="replace", index=False)
    print(f"  silver_crm              {len(silver):>6} rows")
    return silver


def run():
    print("SILVER: cleaning, typing, conforming")
    conn = sqlite3.connect(DB_PATH)

    dim_customer = build_dim_customer(conn)
    dim_material = build_dim_material(conn)
    bridge = build_customer_crosswalk(conn, dim_customer)
    build_fact_sales(conn, dim_customer, dim_material)
    build_fact_payment(conn, dim_customer)
    build_fact_web_session(conn, bridge)
    build_fact_inventory(conn, dim_material)
    build_silver_crm(conn, bridge)

    conn.commit()
    conn.close()
    print("Silver complete\n")


if __name__ == "__main__":
    run()
