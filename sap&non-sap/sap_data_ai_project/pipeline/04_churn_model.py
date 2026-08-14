"""
CHURN RISK MODEL

Label definition (state this explicitly in interviews — there's no
"churned" flag in real SAP/CRM data, you have to construct one):

    A customer is labeled CHURNED if their most recent order was more than
    CHURN_WINDOW_DAYS before the SNAPSHOT_DATE, given they had ordered at
    least once before. Customers with zero orders ever are excluded from
    training (we can't call "never bought" churn — that's a different
    problem, prospecting, not retention).

This is a standard recency-based churn proxy used when you don't have a
subscription/contract end date to anchor on (which is the SAP ECC reality
for transactional/wholesale customers, as opposed to SaaS).
"""

import sqlite3
import numpy as np
import pandas as pd
from datetime import datetime
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.model_selection import train_test_split
from sklearn.metrics import roc_auc_score, classification_report
from sklearn.preprocessing import LabelEncoder

DB_PATH = "/Users/macbook/Downloads/sap&non-sap/sap_data_ai_project/warehouse.db"
SNAPSHOT_DATE = datetime(2026, 8, 1)   # matches the max order date in the data
CHURN_WINDOW_DAYS = 180


def build_feature_table(conn):
    df = pd.read_sql("""
        SELECT customer_key, sap_customer_id, country, industry, customer_type,
               total_orders, lifetime_order_value, most_recent_order_date,
               total_paid, failed_payment_count, total_web_sessions,
               web_conversion_rate
        FROM customer_360
        WHERE total_orders > 0
    """, conn)

    df["most_recent_order_date"] = pd.to_datetime(df["most_recent_order_date"])
    df["days_since_last_order"] = (SNAPSHOT_DATE - df["most_recent_order_date"]).dt.days
    df["avg_order_value"] = df["lifetime_order_value"] / df["total_orders"].replace(0, np.nan)
    df["payment_failure_rate"] = df["failed_payment_count"] / df["total_orders"].replace(0, np.nan)
    df["is_engaged_online"] = (df["total_web_sessions"] > 0).astype(int)

    # LABEL
    df["churned"] = (df["days_since_last_order"] > CHURN_WINDOW_DAYS).astype(int)

    return df


def train_churn_model(df):
    feature_cols = [
        "total_orders", "lifetime_order_value", "avg_order_value",
        "total_paid", "payment_failure_rate", "total_web_sessions",
        "web_conversion_rate", "is_engaged_online",
    ]
    cat_cols = ["country", "industry", "customer_type"]

    model_df = df.copy()
    encoders = {}
    for c in cat_cols:
        le = LabelEncoder()
        model_df[c + "_enc"] = le.fit_transform(model_df[c].astype(str))
        encoders[c] = le
        feature_cols.append(c + "_enc")

    model_df[feature_cols] = model_df[feature_cols].fillna(0)

    X = model_df[feature_cols]
    y = model_df["churned"]

    print(f"  Churn rate in data: {y.mean():.1%}  ({y.sum()} of {len(y)} customers)")

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.25, random_state=42, stratify=y)

    clf = GradientBoostingClassifier(n_estimators=150, max_depth=3, random_state=42)
    clf.fit(X_train, y_train)

    y_pred = clf.predict(X_test)
    y_proba = clf.predict_proba(X_test)[:, 1]

    print(f"  Test AUC: {roc_auc_score(y_test, y_proba):.3f}")
    print(classification_report(y_test, y_pred, target_names=["Retained", "Churned"]))

    importances = pd.Series(clf.feature_importances_, index=feature_cols).sort_values(ascending=False)
    print("  Top features:\n", importances.head(6).to_string())

    # score ALL customers (not just test set) for the output table
    model_df["churn_probability"] = clf.predict_proba(model_df[feature_cols])[:, 1]
    model_df["churn_risk_tier"] = pd.cut(
        model_df["churn_probability"], bins=[0, 0.3, 0.6, 1.0],
        labels=["Low", "Medium", "High"])

    return clf, model_df


def save_scores(conn, scored_df):
    out = scored_df[[
        "customer_key", "sap_customer_id", "days_since_last_order",
        "churned", "churn_probability", "churn_risk_tier"
    ]].copy()
    out.to_sql("ml_churn_scores", conn, if_exists="replace", index=False)
    print(f"  Saved ml_churn_scores: {len(out)} rows")


def run():
    print("CHURN MODEL")
    conn = sqlite3.connect(DB_PATH)

    df = build_feature_table(conn)
    print(f"  Training population: {len(df)} customers with order history")

    clf, scored = train_churn_model(df)
    save_scores(conn, scored)

    conn.commit()
    conn.close()
    print("Churn model complete\n")


if __name__ == "__main__":
    run()
