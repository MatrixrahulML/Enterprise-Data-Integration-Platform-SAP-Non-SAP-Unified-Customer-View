"""
Generates SAP ECC-shaped sample data.

Why these specific tables/fields:
- KNA1  : General customer master (SAP's actual table name for this)
- MARA  : General material master
- VBAK  : Sales document header (orders)
- VBAP  : Sales document item (line items)
These four are the most commonly referenced SAP SD (Sales & Distribution)
tables in real ECC integration work, and their field names below
(KUNNR, MATNR, VBELN, NETWR, etc.) are the actual SAP field names —
using them correctly is what signals real SAP exposure on a resume/project,
not just "a customers table."
"""

import random
import numpy as np
import pandas as pd
from datetime import datetime, timedelta

random.seed(42)
np.random.seed(42)

N_CUSTOMERS = 500
N_MATERIALS = 300
N_ORDERS = 4000
START_DATE = datetime(2023, 1, 1)
END_DATE = datetime(2026, 8, 1)

# ---------- reference lists (kept small & realistic, not exhaustive) ----------
FIRST_NAMES = ["James","Maria","Wei","Fatima","John","Anna","David","Priya","Carlos","Emma",
               "Mohammed","Sofia","Liu","Grace","Omar","Elena","Ahmed","Laura","Kenji","Aisha"]
LAST_NAMES = ["Smith","Garcia","Chen","Khan","Johnson","Müller","Silva","Patel","Rossi","Kim",
              "Nguyen","Kowalski","Andersen","Costa","Ali","Novak","Ibrahim","Tanaka","Diallo","Lopez"]
COMPANY_SUFFIX = ["GmbH","Ltd","Inc","LLC","AG","Retail Group","Trading Co","Holdings","Partners","& Sons"]
INDUSTRIES = ["Retail","Manufacturing","Automotive","Healthcare","FMCG","Electronics","Logistics","Pharma"]
COUNTRIES = ["DE","US","IN","GB","FR","AE","SG","BR","CN","JP"]
COUNTRY_CITY = {
    "DE": ["Berlin","Munich","Hamburg"], "US": ["New York","Chicago","Dallas"],
    "IN": ["Mumbai","Bangalore","Delhi"], "GB": ["London","Manchester"],
    "FR": ["Paris","Lyon"], "AE": ["Dubai","Abu Dhabi"], "SG": ["Singapore"],
    "BR": ["Sao Paulo","Rio de Janeiro"], "CN": ["Shanghai","Shenzhen"], "JP": ["Tokyo","Osaka"]
}
MATERIAL_GROUPS = {
    "ELEC": ("Electronics", ["Wireless Mouse","USB-C Hub","Bluetooth Speaker","Monitor Stand","Webcam"]),
    "APPL": ("Appliances", ["Coffee Maker","Air Fryer","Blender","Toaster","Kettle"]),
    "FURN": ("Furniture", ["Office Chair","Standing Desk","Bookshelf","Filing Cabinet"]),
    "APRL": ("Apparel", ["Cotton T-Shirt","Denim Jacket","Running Shoes","Wool Sweater"]),
    "GROC": ("Grocery", ["Olive Oil 1L","Basmati Rice 5kg","Roasted Coffee 500g","Pasta 1kg"]),
}
SALES_ORG = ["1000", "2000", "3000"]           # SAP VKORG
DIST_CHANNEL = ["10", "20"]                     # SAP VTWEG (10=Direct,20=Wholesale)
DIVISION = ["00", "01", "02"]                   # SAP SPART
ORDER_TYPE = ["OR", "RE", "CR"]                 # OR=Standard Order, RE=Returns, CR=Credit Memo
DOC_STATUS = ["C", "B", "A"]                    # C=Complete, B=Partially processed, A=Open

def rand_date(start, end):
    delta = end - start
    return start + timedelta(days=random.randint(0, delta.days))

def sap_date(dt):
    """SAP internal date format YYYYMMDD as string (this is how SAP actually stores dates)."""
    return dt.strftime("%Y%m%d")

# ================================================================
# KNA1 - Customer Master (General Data)
# ================================================================
def generate_kna1():
    rows = []
    for i in range(N_CUSTOMERS):
        kunnr = f"{100000 + i}"  # SAP customer numbers are typically 10-digit, zero padded; simplified here
        country = random.choice(COUNTRIES)
        city = random.choice(COUNTRY_CITY[country])
        is_company = random.random() < 0.7
        if is_company:
            name = f"{random.choice(LAST_NAMES)} {random.choice(COMPANY_SUFFIX)}"
        else:
            name = f"{random.choice(FIRST_NAMES)} {random.choice(LAST_NAMES)}"
        rows.append({
            "KUNNR": kunnr,                       # Customer number (PK)
            "NAME1": name,                        # Name
            "LAND1": country,                     # Country key
            "ORT01": city,                        # City
            "PSTLZ": f"{random.randint(10000,99999)}",  # Postal code
            "STRAS": f"{random.randint(1,999)} {random.choice(['Main St','Industrial Rd','Market Ave','Park Blvd'])}",
            "TELF1": f"+{random.randint(1,99)}-{random.randint(1000000,9999999)}",  # Telephone
            "KTOKD": "0001" if is_company else "0002",  # Customer account group
            "BRSCH": random.choice(INDUSTRIES),   # Industry key (non-standard simplification)
            "ERDAT": sap_date(rand_date(datetime(2018,1,1), datetime(2024,1,1))),  # Created on
        })
    return pd.DataFrame(rows)

# ================================================================
# MARA - Material Master (General Data)
# ================================================================
def generate_mara():
    rows = []
    mat_id = 1
    for grp_code, (grp_name, items) in MATERIAL_GROUPS.items():
        for item_name in items:
            for variant in range(N_MATERIALS // (len(MATERIAL_GROUPS) * 5) + 1):
                if mat_id > N_MATERIALS:
                    break
                matnr = f"{grp_code}-{mat_id:05d}"
                rows.append({
                    "MATNR": matnr,                            # Material number (PK)
                    "MAKTX": f"{item_name}" + (f" V{variant}" if variant else ""),  # Description
                    "MATKL": grp_code,                         # Material group
                    "MTART": random.choice(["FERT","HAWA","ROH"]),  # Material type (Finished/Trading/Raw)
                    "MEINS": random.choice(["EA","KG","L"]),   # Base unit of measure
                    "BRGEW": round(random.uniform(0.1, 15.0), 2),  # Gross weight
                    "NTGEW": round(random.uniform(0.05, 14.5), 2), # Net weight
                    "STDPR": round(random.uniform(5, 500), 2), # Standard price
                    "ERSDA": sap_date(rand_date(datetime(2019,1,1), datetime(2024,1,1))),  # Created on
                })
                mat_id += 1
    return pd.DataFrame(rows)

# ================================================================
# VBAK - Sales Document Header  /  VBAP - Sales Document Item
# ================================================================
def generate_sales_orders(kna1, mara):
    header_rows, item_rows = [], []
    customer_ids = kna1["KUNNR"].tolist()
    material_ids = mara.set_index("MATNR")["STDPR"].to_dict()
    mat_list = list(material_ids.keys())

    for i in range(N_ORDERS):
        vbeln = f"{4500000000 + i}"  # SAP sales doc numbers commonly start in this range
        order_date = rand_date(START_DATE, END_DATE)
        kunnr = random.choice(customer_ids)
        header_rows.append({
            "VBELN": vbeln,                          # Sales document number (PK)
            "ERDAT": sap_date(order_date),           # Created on
            "AUART": random.choice(ORDER_TYPE),      # Sales document type
            "VKORG": random.choice(SALES_ORG),       # Sales organization
            "VTWEG": random.choice(DIST_CHANNEL),    # Distribution channel
            "SPART": random.choice(DIVISION),        # Division
            "KUNNR": kunnr,                          # Sold-to party -> FK to KNA1
            "GBSTK": random.choice(DOC_STATUS),      # Overall processing status
            "NETWR": 0.0,                            # Net value (filled after items)
            "WAERK": "USD" if random.random() < 0.6 else random.choice(["EUR","GBP","INR"]),  # Currency
        })

        n_items = random.randint(1, 5)
        order_total = 0.0
        chosen_materials = random.sample(mat_list, min(n_items, len(mat_list)))
        for pos, matnr in enumerate(chosen_materials, start=1):
            qty = random.randint(1, 50)
            unit_price = material_ids[matnr]
            net_value = round(qty * unit_price * random.uniform(0.9, 1.05), 2)  # small price variance
            order_total += net_value
            item_rows.append({
                "VBELN": vbeln,                       # Sales document number -> FK to VBAK
                "POSNR": f"{pos*10:06d}",             # Item number (SAP convention: 000010, 000020...)
                "MATNR": matnr,                       # Material -> FK to MARA
                "KWMENG": qty,                        # Order quantity
                "NETWR": net_value,                   # Net value for the item
                "ABGRU": "" if random.random() > 0.05 else random.choice(["01","02","03"]),  # Rejection reason
            })
        header_rows[-1]["NETWR"] = round(order_total, 2)

    return pd.DataFrame(header_rows), pd.DataFrame(item_rows)


if __name__ == "__main__":
    print("Generating KNA1 (Customer Master)...")
    kna1 = generate_kna1()

    print("Generating MARA (Material Master)...")
    mara = generate_mara()

    print("Generating VBAK/VBAP (Sales Orders + Items)...")
    vbak, vbap = generate_sales_orders(kna1, mara)

    out = "/Users/macbook/Downloads/sap&non-sap/sap_data_ai_project/data"
    kna1.to_csv(f"{out}/SAP_KNA1_customer_master.csv", index=False)
    mara.to_csv(f"{out}/SAP_MARA_material_master.csv", index=False)
    vbak.to_csv(f"{out}/SAP_VBAK_sales_header.csv", index=False)
    vbap.to_csv(f"{out}/SAP_VBAP_sales_items.csv", index=False)

    print(f"\nKNA1: {len(kna1)} customers")
    print(f"MARA: {len(mara)} materials")
    print(f"VBAK: {len(vbak)} orders")
    print(f"VBAP: {len(vbap)} order line items")
    print("\nSample KNA1:\n", kna1.head(3).to_string())
    print("\nSample VBAK:\n", vbak.head(3).to_string())
