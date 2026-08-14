"""
GOLD LAYER — business-ready aggregates + the unified customer_360 view.

This is the layer a Power BI / SAP BusinessObjects / Tableau dashboard
would actually connect to. Nobody should be pointing a BI tool at Bronze
or Silver in a real deployment — that's the whole point of having Gold.
"""

import sqlite3
import pandas as pd

DB_PATH = "/Users/macbook/Downloads/sap&non-sap/sap_data_ai_project/warehouse.db"


def build_agg_sales_by_customer(conn):
    q = """
    SELECT
        customer_key,
        COUNT(DISTINCT sap_order_id) AS total_orders,
        SUM(net_value)               AS lifetime_order_value,
        AVG(net_value)               AS avg_line_value,
        MAX(order_date)              AS most_recent_order_date
    FROM fact_sales
    WHERE customer_key IS NOT NULL AND is_rejected = 0
    GROUP BY customer_key
    """
    df = pd.read_sql(q, conn)
    df.to_sql("agg_sales_by_customer", conn, if_exists="replace", index=False)
    print(f"  agg_sales_by_customer      {len(df):>6} rows")


def build_agg_payments_by_customer(conn):
    q = """
    SELECT
        customer_key,
        SUM(CASE WHEN status = 'succeeded' THEN amount_usd ELSE 0 END) AS total_paid,
        SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END)             AS failed_payment_count,
        SUM(CASE WHEN status = 'refunded' THEN amount_usd ELSE 0 END)  AS total_refunded
    FROM fact_payment
    WHERE customer_key IS NOT NULL
    GROUP BY customer_key
    """
    df = pd.read_sql(q, conn)
    df.to_sql("agg_payments_by_customer", conn, if_exists="replace", index=False)
    print(f"  agg_payments_by_customer   {len(df):>6} rows")


def build_agg_web_by_customer(conn):
    q = """
    SELECT
        customer_key,
        COUNT(*)                                   AS total_web_sessions,
        AVG(duration_sec)                          AS avg_session_duration_sec,
        CAST(SUM(converted) AS FLOAT) / COUNT(*)    AS conversion_rate
    FROM fact_web_session
    WHERE customer_key IS NOT NULL
    GROUP BY customer_key
    """
    df = pd.read_sql(q, conn)
    df.to_sql("agg_web_by_customer", conn, if_exists="replace", index=False)
    print(f"  agg_web_by_customer        {len(df):>6} rows")


def build_latest_crm_by_customer(conn):
    q = """
    SELECT customer_key, pipeline_stage, account_owner, interaction_date
    FROM silver_crm s
    WHERE customer_key IS NOT NULL
      AND interaction_date = (
          SELECT MAX(interaction_date) FROM silver_crm s2
          WHERE s2.customer_key = s.customer_key
      )
    GROUP BY customer_key
    """
    df = pd.read_sql(q, conn)
    df.to_sql("latest_crm_by_customer", conn, if_exists="replace", index=False)
    print(f"  latest_crm_by_customer     {len(df):>6} rows")


def build_customer_360(conn):
    """
    THE unified customer/business view described in the job posting.
    Every join is LEFT OUTER from dim_customer so no customer silently
    disappears just because they have no web/CRM/payment history.
    """
    q = """
    CREATE VIEW IF NOT EXISTS customer_360 AS
    SELECT
        c.customer_key,
        c.sap_customer_id,
        c.customer_name,
        c.country,
        c.industry,
        c.customer_type,
        COALESCE(s.total_orders, 0)              AS total_orders,
        COALESCE(s.lifetime_order_value, 0.0)     AS lifetime_order_value,
        s.most_recent_order_date,
        COALESCE(p.total_paid, 0.0)               AS total_paid,
        COALESCE(p.failed_payment_count, 0)       AS failed_payment_count,
        COALESCE(w.total_web_sessions, 0)         AS total_web_sessions,
        ROUND(COALESCE(w.conversion_rate, 0.0), 4) AS web_conversion_rate,
        crm.pipeline_stage                        AS latest_crm_stage,
        crm.account_owner                         AS crm_owner
    FROM dim_customer c
    LEFT JOIN agg_sales_by_customer    s   ON c.customer_key = s.customer_key
    LEFT JOIN agg_payments_by_customer p   ON c.customer_key = p.customer_key
    LEFT JOIN agg_web_by_customer      w   ON c.customer_key = w.customer_key
    LEFT JOIN latest_crm_by_customer   crm ON c.customer_key = crm.customer_key
    """
    conn.execute("DROP VIEW IF EXISTS customer_360")
    conn.execute(q)
    conn.commit()

    check = pd.read_sql("SELECT COUNT(*) AS n FROM customer_360", conn)
    print(f"  customer_360 VIEW created  ({check['n'][0]} customers, all of dim_customer preserved)")


def run():
    print("GOLD: business aggregates + unified view")
    conn = sqlite3.connect(DB_PATH)

    build_agg_sales_by_customer(conn)
    build_agg_payments_by_customer(conn)
    build_agg_web_by_customer(conn)
    build_latest_crm_by_customer(conn)
    build_customer_360(conn)

    conn.close()
    print("Gold complete\n")


if __name__ == "__main__":
    run()
