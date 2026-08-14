# Enterprise Data Integration Platform: SAP + Non-SAP Unified Customer View

A working, end-to-end data platform that integrates SAP ECC with four
non-SAP sources (CRM, PostgreSQL-bound inventory, MySQL-bound web
analytics, and a REST payments API) into a single unified customer view —
plus a churn model, a next-best-offer recommender, and a natural-language
query tool on top.

Built to demonstrate the core responsibilities of a **Senior Data & AI
Engineer** role: multi-source integration, ETL/ELT pipeline design, data
modeling, BI-ready outputs, and applied ML/GenAI — using real, running code
against realistic (synthetically generated but structurally accurate) data,
not a slide deck.

```
SAP ECC (KNA1/MARA/VBAK/VBAP)  ─┐
CRM export (CSV/XLSX)          │
Inventory (→ PostgreSQL)       ├──▶  Bronze  ──▶  Silver  ──▶  Gold  ──▶  ML + GenAI
Web activity (→ MySQL)         │      (raw)    (conformed)  (star schema   (churn, NBO,
Payments (REST API / JSON)    ─┘                              + customer_360)  NL query)
```

---

## Why this project

The job posting this was built against asks for exactly this shape of
work: *"Integrate SAP & non-SAP data sources," "Develop scalable ETL/ELT
pipelines," "Create dashboards and analytics," "Develop AI, GenAI &
Machine Learning solutions," "Ensure data quality, governance, security &
performance across platforms."* Rather than describe those skills, this
project does each of them against data engineered to have the same
reconciliation problems real enterprise data has — inconsistent customer
identifiers, four different date formats, currency stored two different
ways, and partial data coverage across sources.

**A note on the data:** SAP ECC and enterprise CRM/warehouse systems
aren't available as free public datasets, so the source data here is
synthetically generated — but generated to be *structurally* realistic:
correct SAP table/field names (KNA1, MARA, VBAK/VBAP and their actual
field names like KUNNR, MATNR, NETWR), and deliberately inconsistent
non-SAP sources that mirror real integration pain points rather than a
clean, pre-joined dataset. This is stated openly rather than presented as
real production data — see [Honest Scope](#honest-scope--limitations)
below.

---

## Architecture

**Medallion architecture** (Bronze → Silver → Gold), the standard pattern
in Microsoft Fabric / OneLake:

| Layer | What happens | Why |
|---|---|---|
| **Bronze** | Raw ingestion, zero transformation, source format preserved, `_ingested_at` / `_source_system` audit columns added | Replay-ability — if a Silver rule turns out wrong, re-run from Bronze without re-pulling from source systems |
| **Silver** | Cleaning, typing, date/currency normalization, customer ID reconciliation via a bridge table, JSON flattening | This is where the actual integration work happens |
| **Gold** | Star schema (dimensions + fact tables), per-customer aggregates, the `customer_360` view | What a BI tool or ML model should actually query — never Bronze/Silver directly |

Full design rationale, the schema mapping table, and every reconciliation
decision are documented in [`DATA_MODEL_DESIGN.md`](./DATA_MODEL_DESIGN.md).

### The core integration problem: four different customer IDs

| Source | Customer identifier | How it's resolved |
|---|---|---|
| SAP (source of truth) | `KUNNR` (e.g. `100000`) | — |
| CRM | `CRM-10000` | Direct crosswalk field in the source data |
| Web activity | `matchedSapCustomer`, present on only **35%** of sessions | Direct match where present; **65% kept as anonymous, not dropped** |
| Payments (REST API) | nested in `metadata.sap_customer` | Flattened out of JSON in Silver |

All four are reconciled through a single `bridge_customer_crosswalk`
table. Downstream Gold tables join through the bridge — never directly
against a raw source ID — so the reconciliation logic lives in exactly
one place.

---

## What's in this repo

```
├── README.md                      you are here
├── DATA_MODEL_DESIGN.md           full architecture + schema mapping doc
├── generate_sap_data.py           generates SAP ECC-shaped data (KNA1/MARA/VBAK/VBAP)
├── generate_nonsap_data.py        generates CRM/inventory/web/payments data
├── data/                          8 generated source files (~14K records total)
├── pipeline/
│   ├── 01_bronze_ingest.py        raw ingestion, all 8 sources
│   ├── 02_silver_transform.py     cleaning, typing, customer crosswalk, star schema build
│   ├── 03_gold_aggregate.py       per-customer aggregates + customer_360 view
│   ├── 04_churn_model.py          churn risk scoring (GradientBoostingClassifier)
│   └── 05_next_best_offer.py      product recommendations (item-based collaborative filtering)
├── run_pipeline.py                runs Bronze → Silver → Gold end to end
├── warehouse.db                   built SQLite warehouse (query it directly)
└── customer_query_tool.jsx        natural-language query interface (React artifact)
```

---

## Running it

```bash
pip install pandas numpy scikit-learn

python3 generate_sap_data.py        # builds data/SAP_*.csv
python3 generate_nonsap_data.py     # builds data/CRM_*, inventory, web, payments

python3 run_pipeline.py             # Bronze -> Silver -> Gold, builds warehouse.db

python3 pipeline/04_churn_model.py       # optional: churn scoring
python3 pipeline/05_next_best_offer.py   # optional: recommendations
```

Then query the result directly:

```bash
sqlite3 warehouse.db "SELECT * FROM customer_360 ORDER BY lifetime_order_value DESC LIMIT 10;"
```

`customer_360` is a single view answering "who is this customer, across
every system" — SAP order history, payment behavior, web engagement, and
CRM pipeline stage, in one row per customer. This is the literal "unified
customer/business view" the source job posting calls for.

---

## The ML / GenAI layer

Most integration projects stop at the pipeline. Two applied-ML pieces sit
on top of `customer_360` here, plus a GenAI interface — covering the "AI,
GenAI & Machine Learning solutions" requirement directly.

### Churn risk model

Gradient boosting classifier predicting churn from order recency, payment
failure rate, and web engagement. The churn label itself had to be
constructed — there's no "churned" flag in transactional SAP/CRM data —
defined here as *no order in the trailing 180 days, given at least one
prior order*. That definition, and why it's the right one for a
transactional (non-subscription) business, is documented in the script
itself, because "how did you define the label" is the first question this
kind of model gets in an interview.

**Test AUC: 0.638.** Reported as-is rather than tuned to look better,
because it's an honest reflection of a real constraint: the underlying
data is synthetically generated and doesn't carry genuine behavioral
churn signal by construction. On real SAP/CRM data — where recency,
payment friction, and engagement actually correlate with attrition for
real business reasons — the same pipeline would be expected to perform
meaningfully better. Stating this openly is itself the point: it shows
the model was evaluated honestly, not tuned until the number looked good.

### Next-best-offer

Item-based collaborative filtering (cosine similarity over a
customer × material purchase matrix) rather than a black-box recommender,
chosen deliberately:
- **Explainable** — "recommended because they already buy similar
  products" is something a sales rep can act on and defend
- **No cold-start problem** for the ~500 customers with purchase history
- A separate, documented fallback (most-popular-by-country/industry
  segment) handles new customers, since cold-start handling is a near-
  guaranteed follow-up question

### Natural-language query tool

`customer_query_tool.jsx` — ask a question in plain English
("Which high-value customers are at risk of churning?"), and Claude
translates it into a small, sandboxed JavaScript filter/aggregation
function that runs against the `customer_360` dataset in-browser. Results
render as a table; the generated logic is inspectable in a collapsible
panel, on purpose — showing *why* an LLM produced an answer matters as
much as the answer itself when the audience is technical.

This is a deliberately safer pattern than having the model write raw SQL
against a live database: the generated code runs in a constrained scope
with only the dataset in reach, nothing else.

---

## Mapping back to the job posting

| Requirement | Where it's demonstrated |
|---|---|
| Build and manage enterprise data platforms using Microsoft Fabric, Azure & SAP BODS | Medallion architecture (Bronze/Silver/Gold) mirrors the Fabric/OneLake pattern; SAP-shaped source data modeled on real ECC tables |
| Develop scalable ETL/ELT pipelines and integrate SAP & non-SAP data sources | `pipeline/01–03`, the customer ID crosswalk, 4-source reconciliation |
| Create dashboards and analytics using Power BI, SAP BusinessObjects, Tableau | `customer_360` and the Gold star schema are built as the BI-ready query layer (see [Next Steps](#next-steps)) |
| Develop AI, GenAI & Machine Learning solutions | Churn model, next-best-offer, NL query tool |
| Ensure data quality, governance, security & performance across platforms | Explicit null-handling strategy, audit columns, documented reconciliation decisions in `DATA_MODEL_DESIGN.md` |

---

## Honest scope & limitations

Worth being direct about, since it'll come up:

- **Data is synthetic, not real SAP/CRM extracts.** Field names, key
  structures, and data-quality patterns (missing values, ID mismatches,
  format inconsistencies) are modeled to be realistic, but this isn't a
  live SAP connection.
- **SQLite stands in for PostgreSQL/MySQL/Fabric.** The SQL is portable —
  swapping in real connection strings is the main remaining step, not a
  redesign — but it hasn't been run against real instances of those
  systems yet.
- **Churn AUC (0.638) reflects synthetic data, not model ceiling.** Noted
  above; not hidden.
- **No live dashboard yet.** `customer_360` is built to be BI-ready, but a
  Power BI/Tableau layer on top isn't built out in this repo yet.

## Next steps

- Port Silver/Gold to real PostgreSQL + MySQL + a Fabric workspace
- Build the Power BI dashboard directly on `customer_360`
- Add SCD Type 2 history tracking on `dim_customer` (noted as Type 1 in
  the current design — documented as the production-grade extension)
