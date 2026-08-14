"""
Generates the non-SAP sources. Each source is DELIBERATELY inconsistent
with SAP and with each other in realistic ways:
  - different customer identifier formats (needs a mapping/crosswalk)
  - different date formats
  - different field naming conventions (snake_case vs camelCase vs SAP caps)
  - some missing/dirty values (nulls, inconsistent casing)
This is what makes the later "schema mapping / normalization" step of the
project real work instead of a formality — a huge part of the interview
story here is "how did you reconcile these."
"""

import random
import json
import numpy as np
import pandas as pd
from datetime import datetime, timedelta

random.seed(7)
np.random.seed(7)

OUT = "/Users/macbook/Downloads/sap&non-sap/sap_data_ai_project/data"

# Reuse the same customer pool logic so joins are actually possible later,
# but expose customers under DIFFERENT ids per system (realistic pain point).
N_CUSTOMERS = 500
kna1 = pd.read_csv(f"{OUT}/SAP_KNA1_customer_master.csv", dtype=str)
mara = pd.read_csv(f"{OUT}/SAP_MARA_material_master.csv", dtype=str)

# ============================================================
# 1. CRM data (CSV/Excel export) - Salesforce/HubSpot-style
#    Customer interactions / leads / opportunities
# ============================================================
def generate_crm():
    rows = []
    lead_sources = ["Website Form","Trade Show","Referral","Cold Call","Email Campaign","Partner"]
    stages = ["Lead","Qualified","Proposal Sent","Negotiation","Closed Won","Closed Lost"]
    reps = ["A. Torres","M. Becker","S. Iyer","J. Novak","R. Alsaadi","L. Fontaine"]

    # crosswalk: every 1-in-1 mapping to a SAP customer, but under a CRM-style id
    sap_customers = kna1["KUNNR"].tolist()
    for i, kunnr in enumerate(sap_customers):
        if random.random() < 0.85:  # not every SAP customer has CRM history
            crm_id = f"CRM-{10000+i}"
            n_interactions = random.randint(1, 4)
            for _ in range(n_interactions):
                interaction_date = datetime(2023,1,1) + timedelta(days=random.randint(0, 950))
                rows.append({
                    "crm_customer_id": crm_id,
                    "sap_customer_ref": kunnr,   # <- the crosswalk field (in real life, this often does NOT exist and must be fuzzy-matched on name/address)
                    "interaction_date": interaction_date.strftime("%m/%d/%Y"),  # US format, differs from SAP's YYYYMMDD
                    "lead_source": random.choice(lead_sources),
                    "pipeline_stage": random.choice(stages),
                    "deal_value_usd": round(random.uniform(500, 45000), 2) if random.random() < 0.7 else None,
                    "account_owner": random.choice(reps),
                    "notes": random.choice([
                        "Follow up next quarter", "Interested in bulk pricing",
                        "Requested product demo", "", "Escalated to account manager", None
                    ]),
                })
    return pd.DataFrame(rows)

# ============================================================
# 2. Inventory system (-> PostgreSQL) - warehouse stock levels
# ============================================================
def generate_inventory():
    rows = []
    warehouses = [("WH-EAST","Newark, NJ"), ("WH-WEST","Reno, NV"),
                  ("WH-EU","Rotterdam, NL"), ("WH-APAC","Singapore")]
    materials = mara["MATNR"].tolist()
    for matnr in materials:
        for wh_code, wh_location in warehouses:
            if random.random() < 0.75:  # not every material stocked everywhere
                rows.append({
                    "sku": matnr,                     # matches SAP MATNR directly - easy join
                    "warehouse_code": wh_code,
                    "warehouse_location": wh_location,
                    "qty_on_hand": random.randint(0, 5000),
                    "qty_reserved": random.randint(0, 300),
                    "reorder_point": random.randint(50, 500),
                    "last_stock_check": (datetime(2026,7,1) - timedelta(days=random.randint(0,60))).isoformat(),
                    "stock_status": random.choices(
                        ["In Stock","Low Stock","Out of Stock"], weights=[0.7,0.2,0.1])[0],
                })
    return pd.DataFrame(rows)

# ============================================================
# 3. Web activity (-> MySQL) - clickstream / session summary
# ============================================================
def generate_web_activity():
    rows = []
    pages = ["/home","/product","/cart","/checkout","/support","/pricing"]
    devices = ["desktop","mobile","tablet"]
    sap_customers = kna1["KUNNR"].tolist()
    for i in range(6000):
        # Many web sessions are anonymous (no customer match) - realistic
        is_known = random.random() < 0.35
        session_date = datetime(2024,1,1) + timedelta(days=random.randint(0, 950))
        rows.append({
            "sessionId": f"sess_{i:06d}",
            "custEmailHash": f"user{random.randint(1,500)}@example.com" if is_known else None,
            "matchedSapCustomer": random.choice(sap_customers) if is_known else None,
            "pageViews": random.randint(1, 25),
            "landingPage": random.choice(pages),
            "device": random.choice(devices),
            "sessionDurationSec": random.randint(5, 1800),
            "converted": random.random() < 0.08,
            "eventTimestamp": session_date.strftime("%Y-%m-%dT%H:%M:%S"),
        })
    return pd.DataFrame(rows)

# ============================================================
# 4. Payments (-> REST API, Stripe-like JSON) - transactions
# ============================================================
def generate_payments():
    records = []
    sap_orders = pd.read_csv(f"{OUT}/SAP_VBAK_sales_header.csv", dtype=str)
    sample_orders = sap_orders.sample(n=min(3000, len(sap_orders)), random_state=1)
    for _, order in sample_orders.iterrows():
        records.append({
            "id": f"pi_{random.randint(10**14, 10**15-1)}",
            "object": "payment_intent",
            "amount": int(round(float(order["NETWR"]) * 100)),  # cents, Stripe-style
            "currency": order["WAERK"].lower(),
            "status": random.choices(
                ["succeeded","succeeded","succeeded","pending","failed","refunded"],
                weights=[0.7,0.05,0.05,0.08,0.07,0.05])[0],
            "metadata": {
                "sap_sales_doc": order["VBELN"],
                "sap_customer": order["KUNNR"],
            },
            "payment_method_type": random.choice(["card","bank_transfer","paypal","wallet"]),
            "created": int((datetime(2024,1,1) + timedelta(
                days=random.randint(0, 900))).timestamp()),
        })
    return records


if __name__ == "__main__":
    print("Generating CRM data...")
    crm = generate_crm()
    crm.to_csv(f"{OUT}/CRM_interactions.csv", index=False)
    try:
        crm.to_excel(f"{OUT}/CRM_interactions.xlsx", index=False)
    except Exception as e:
        print("  (xlsx skip:", e, ")")

    print("Generating inventory (Postgres-bound) data...")
    inv = generate_inventory()
    inv.to_csv(f"{OUT}/inventory_postgres.csv", index=False)

    print("Generating web activity (MySQL-bound) data...")
    web = generate_web_activity()
    web.to_csv(f"{OUT}/web_activity_mysql.csv", index=False)

    print("Generating payments (REST API JSON) data...")
    pay = generate_payments()
    with open(f"{OUT}/payments_api.json", "w") as f:
        json.dump(pay, f, indent=2)

    print(f"\nCRM interactions: {len(crm)}")
    print(f"Inventory rows: {len(inv)}")
    print(f"Web sessions: {len(web)}")
    print(f"Payment records: {len(pay)}")
    print("\nSample CRM:\n", crm.head(3).to_string())
    print("\nSample inventory:\n", inv.head(3).to_string())
    print("\nSample web activity:\n", web.head(3).to_string())
    print("\nSample payment record:\n", json.dumps(pay[0], indent=2))
