# Unified Enterprise Data Model
## SAP + Non-SAP Integration Platform — Data Model Design

---

## 1. Layered Architecture

We use a **medallion architecture** (Bronze → Silver → Gold), which is the
standard pattern in Microsoft Fabric / OneLake and the one interviewers will
expect you to name explicitly.

```
BRONZE (Raw)              SILVER (Conformed)          GOLD (Business/Unified)
─────────────────         ─────────────────────       ─────────────────────
SAP_KNA1  ─┐                                            
SAP_MARA   │                                           
SAP_VBAK   │──ingest──▶   dim_customer                 fact_sales
SAP_VBAP  ─┘             dim_material          ──▶     fact_web_session
CRM_interactions ─────▶  dim_date                       fact_payment
inventory_postgres ───▶  fact_inventory_snapshot        customer_360 (view)
web_activity_mysql ───▶  bridge_customer_crosswalk
payments_api.json ────▶

  no schema changes         cleaned, typed,             star schema,
  no joins                  deduplicated,                aggregation-ready,
  source format kept        one grain per table          business-friendly names
  (append-only, raw)        surrogate keys added
```

**Why this layering matters for your story:** Bronze proves you can ingest
heterogeneous raw formats without losing data (audit trail, replay-ability).
Silver proves you can clean/standardize/type data. Gold proves you can model
for business consumption. Naming all three layers explicitly is what
separates "I wrote some pandas joins" from "I built a platform."

---

## 2. The Core Problem: Four Different Customer Identifiers

This is the centerpiece reconciliation challenge, and worth stating plainly
in your writeup because it's the most realistic pain point in the project:

| Source          | Customer identifier              | Match method |
|------------------|----------------------------------|--------------|
| SAP (KNA1/VBAK)  | `KUNNR` (e.g. `100000`)          | Source of truth |
| CRM              | `crm_customer_id` (`CRM-10000`)  | Direct crosswalk field (`sap_customer_ref`) — the easy case |
| Web activity     | `matchedSapCustomer`, present on only **35%** of sessions | Direct match where present; **65% remain unresolved/anonymous** — this is realistic and should NOT be silently dropped |
| Payments (API)   | `metadata.sap_customer`          | Nested in JSON — requires flattening before join |
| Inventory        | *(no customer)*                  | Joins to material, not customer — different grain entirely |

**Design decision:** build a `bridge_customer_crosswalk` table in Silver as
the single place that reconciles identifiers. Never join CRM/web/payments
directly to SAP customer data in Gold — always go through the bridge. This
is a real data-warehousing pattern (bridge tables for many-to-many or
imperfect-match relationships) and it's exactly the kind of design choice
that reads as "understands data modeling," not just "can write joins."

---

## 3. Schema Mapping Table (source → conformed field)

| Conformed field (Silver/Gold) | SAP source | CRM source | Web source | Payments source |
|---|---|---|---|---|
| `customer_key` (surrogate) | generated | generated | generated | generated |
| `sap_customer_id` | `KNA1.KUNNR` | `CRM.sap_customer_ref` | `web.matchedSapCustomer` | `payments.metadata.sap_customer` |
| `customer_name` | `KNA1.NAME1` | — | — | — |
| `country` | `KNA1.LAND1` | — | — | — |
| `industry` | `KNA1.BRSCH` | — | — | — |
| `order_date` | `VBAK.ERDAT` (YYYYMMDD str) | `CRM.interaction_date` (MM/DD/YYYY str) | `web.eventTimestamp` (ISO 8601) | `payments.created` (Unix epoch) |
| `material_id` | `MARA.MATNR` / `VBAP.MATNR` | — | — | — |
| `sku` | = `material_id` | — | — | — (`inventory.sku`) |
| `net_value` | `VBAK.NETWR` (decimal, order currency) | `CRM.deal_value_usd` (decimal, USD only) | — | `payments.amount` (**integer cents**, must divide by 100) |

**Four different date formats, one currency inconsistency (order currency
vs. USD-only CRM values), and amount stored in cents vs. decimal** — each of
these needs an explicit transformation rule in Silver. This table *is* your
transformation spec; keep it in the repo as living documentation.

---

## 4. Gold Layer: Star Schema

```
                    dim_date
                       │
   dim_customer ───fact_sales─── dim_material
                       │
              dim_customer ──fact_payment
                       │
              dim_customer (nullable FK) ──fact_web_session
                       │
                 dim_material ──fact_inventory_snapshot
```

**Fact tables (grain stated explicitly — this matters a lot in interviews):**

| Fact table | Grain (one row = ) | Key measures |
|---|---|---|
| `fact_sales` | one SAP sales order line item | `net_value`, `quantity` |
| `fact_payment` | one payment transaction | `amount_usd`, `status` |
| `fact_web_session` | one web session | `page_views`, `duration_sec`, `converted` (customer_key nullable — anonymous sessions kept, not dropped) |
| `fact_inventory_snapshot` | one SKU × warehouse × snapshot date | `qty_on_hand`, `qty_reserved` |

**Dimension tables:**

| Dimension | Notes |
|---|---|
| `dim_customer` | SCD Type 1 for this project (overwrite); mention SCD Type 2 as the production-grade extension in your writeup — shows you know the concept even if you don't build the full history tracking |
| `dim_material` | conformed from `MARA` |
| `dim_date` | standard calendar dimension, generated, not sourced |

---

## 5. `customer_360` — the Unified View

This is the actual deliverable the job posting is describing ("unified
customer/business view"). It's a Gold-layer **view**, not a physical table,
built by joining the fact tables through `dim_customer`:

```sql
CREATE VIEW customer_360 AS
SELECT
    c.customer_key,
    c.sap_customer_id,
    c.customer_name,
    c.country,
    c.industry,
    COALESCE(s.lifetime_order_value, 0)      AS lifetime_order_value,
    COALESCE(s.total_orders, 0)              AS total_orders,
    COALESCE(p.total_paid, 0)                AS total_paid,
    COALESCE(p.failed_payment_count, 0)      AS failed_payment_count,
    COALESCE(w.total_web_sessions, 0)        AS total_web_sessions,
    COALESCE(w.conversion_rate, 0)           AS web_conversion_rate,
    crm.pipeline_stage                       AS latest_crm_stage,
    crm.account_owner                        AS crm_owner
FROM dim_customer c
LEFT JOIN agg_sales_by_customer   s   ON c.customer_key = s.customer_key
LEFT JOIN agg_payments_by_customer p  ON c.customer_key = p.customer_key
LEFT JOIN agg_web_by_customer     w   ON c.customer_key = w.customer_key
LEFT JOIN latest_crm_by_customer  crm ON c.customer_key = crm.customer_key;
```

Every join is a `LEFT JOIN` from `dim_customer` outward — a customer with no
web activity or no CRM history still appears, with `0`/`NULL` in those
columns rather than disappearing from the view. State this design choice
explicitly in your writeup: **inner joins here would silently undercount
customers**, which is the single most common mistake in "unified customer
view" projects.

---

## 6. What Each Data Quality Issue Demonstrates (map back to the JD)

| Issue in the data | Job posting requirement it demonstrates |
|---|---|
| 4 customer ID formats reconciled via bridge table | "Integrate SAP & non-SAP data sources" |
| SAP `YYYYMMDD` string, CRM `MM/DD/YYYY`, web ISO 8601, payments Unix epoch | "Data transformation," "schema mapping" |
| Payments in cents, CRM in USD-only, SAP in multi-currency | "Data quality, governance... across platforms" |
| 65% of web sessions unmatched to a customer, kept not dropped | Judgment on data completeness vs. loss — good interview talking point |
| Nulls in `deal_value_usd`, `notes` | "Data quality" handling (explicit null strategy, not silent drops) |
| `sku` → `MATNR` direct join vs. customer crosswalk indirect join | Understanding join complexity varies by source, not one-size-fits-all ETL |

---

## Next Step

This doc is the spec. The next artifact is the actual ETL/Python pipeline
that implements Bronze → Silver → Gold against these rules — that's a
natural next step whenever you're ready.
