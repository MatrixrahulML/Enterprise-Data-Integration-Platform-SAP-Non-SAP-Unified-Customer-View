"""
Runs the full Bronze -> Silver -> Gold pipeline in order.
Usage: python3 run_pipeline.py
"""
import subprocess
import sys

STEPS = [
    "/Users/macbook/Downloads/sap&non-sap/sap_data_ai_project/pipeline/01_bronze_ingest.py",
    "/Users/macbook/Downloads/sap&non-sap/sap_data_ai_project/pipeline/02_silver_transform.py",
    "/Users/macbook/Downloads/sap&non-sap/sap_data_ai_project/pipeline/03_gold_aggregate.py",
]

for step in STEPS:
    print(f"{'='*60}\nRUNNING: {step}\n{'='*60}")
    result = subprocess.run([sys.executable, step])
    if result.returncode != 0:
        print(f"FAILED at {step}")
        sys.exit(1)

print("Pipeline complete. Query warehouse.db -> customer_360 to see the unified view.")
