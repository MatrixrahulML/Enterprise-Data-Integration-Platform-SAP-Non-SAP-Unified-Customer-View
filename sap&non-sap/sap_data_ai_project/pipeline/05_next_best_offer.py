"""
NEXT-BEST-OFFER MODEL

Approach: item-based collaborative filtering on the customer x material
purchase matrix. This is the standard, explainable approach for
"customers who bought X also bought Y" style recommendations, and it's
the right choice here (over a black-box neural recommender) because:
  1. The catalog is small (286 materials) - matrix approach is fast and exact
  2. It's explainable to a business stakeholder ("recommended because they
     already buy similar products"), which matters a lot when the
     consumer is a sales rep, not an end-user app
  3. No cold-start problem for existing customers, which is the actual
     population SAP/CRM data covers

For NEW customers (cold start), we fall back to "most popular in their
industry/country segment" - documented explicitly below, since cold-start
handling is a very common follow-up interview question.
"""

import sqlite3
import numpy as np
import pandas as pd
from sklearn.metrics.pairwise import cosine_similarity

DB_PATH = "/Users/macbook/Downloads/sap&non-sap/sap_data_ai_project/warehouse.db"
TOP_N = 5


def build_purchase_matrix(conn):
    sales = pd.read_sql("""
        SELECT customer_key, material_key, SUM(quantity) as total_qty
        FROM fact_sales
        WHERE customer_key IS NOT NULL AND is_rejected = 0
        GROUP BY customer_key, material_key
    """, conn)

    matrix = sales.pivot_table(
        index="customer_key", columns="material_key", values="total_qty", fill_value=0
    )
    return matrix


def build_item_similarity(matrix):
    """Cosine similarity between materials, based on co-purchase patterns."""
    item_vectors = matrix.T  # materials as rows now
    sim = cosine_similarity(item_vectors)
    sim_df = pd.DataFrame(sim, index=matrix.columns, columns=matrix.columns)
    return sim_df


def recommend_for_customer(customer_key, matrix, item_sim, top_n=TOP_N):
    if customer_key not in matrix.index:
        return []

    customer_purchases = matrix.loc[customer_key]
    purchased = customer_purchases[customer_purchases > 0].index.tolist()
    if not purchased:
        return []

    # score every material by summed similarity to what they've already bought,
    # weighted by how much of each they bought
    scores = pd.Series(0.0, index=matrix.columns)
    for mat in purchased:
        weight = customer_purchases[mat]
        scores = scores.add(item_sim[mat] * weight, fill_value=0)

    scores = scores.drop(index=purchased, errors="ignore")  # don't recommend what they already buy
    top = scores.sort_values(ascending=False).head(top_n)
    return list(zip(top.index, top.values))


def build_cold_start_fallback(conn):
    """Most popular material per (country, industry) segment - for new/unmatched customers."""
    q = """
    SELECT c.country, c.industry, f.material_key, COUNT(*) as purchase_count
    FROM fact_sales f
    JOIN dim_customer c ON f.customer_key = c.customer_key
    WHERE f.customer_key IS NOT NULL AND f.is_rejected = 0
    GROUP BY c.country, c.industry, f.material_key
    """
    df = pd.read_sql(q, conn)
    top_per_segment = (df.sort_values("purchase_count", ascending=False)
                          .groupby(["country", "industry"])
                          .head(TOP_N))
    top_per_segment.to_sql("ml_nbo_cold_start_fallback", conn, if_exists="replace", index=False)
    print(f"  Cold-start fallback table built: {len(top_per_segment)} rows "
          f"across {top_per_segment.groupby(['country','industry']).ngroups} segments")


def run():
    print("NEXT-BEST-OFFER MODEL")
    conn = sqlite3.connect(DB_PATH)

    matrix = build_purchase_matrix(conn)
    print(f"  Purchase matrix: {matrix.shape[0]} customers x {matrix.shape[1]} materials")

    item_sim = build_item_similarity(matrix)
    print(f"  Item-item similarity matrix built ({item_sim.shape[0]}x{item_sim.shape[1]})")

    dim_material = pd.read_sql("SELECT material_key, description, material_group FROM dim_material", conn)
    mat_lookup = dim_material.set_index("material_key")[["description", "material_group"]]

    print("\n  Sample recommendations:")
    all_recs = []
    for customer_key in matrix.index:
        recs = recommend_for_customer(customer_key, matrix, item_sim, TOP_N)
        for rank, (material_key, score) in enumerate(recs, start=1):
            all_recs.append({
                "customer_key": customer_key,
                "rank": rank,
                "material_key": material_key,
                "affinity_score": round(float(score), 4),
            })

    recs_df = pd.DataFrame(all_recs)
    recs_df.to_sql("ml_nbo_recommendations", conn, if_exists="replace", index=False)
    print(f"  Saved ml_nbo_recommendations: {len(recs_df)} rows "
          f"({recs_df['customer_key'].nunique()} customers x up to {TOP_N} recs)")

    # show one example customer for sanity-checking
    example_customer = matrix.index[0]
    example_recs = recs_df[recs_df["customer_key"] == example_customer].merge(
        mat_lookup, on="material_key")
    already_bought = mat_lookup.loc[matrix.loc[example_customer][matrix.loc[example_customer] > 0].index]
    print(f"\n  Example - customer_key {example_customer}")
    print(f"  Already buys (sample): {already_bought['description'].head(4).tolist()}")
    print(f"  Recommended: {example_recs[['rank','description','material_group','affinity_score']].to_string(index=False)}")

    build_cold_start_fallback(conn)

    conn.commit()
    conn.close()
    print("Next-best-offer model complete\n")


if __name__ == "__main__":
    run()
