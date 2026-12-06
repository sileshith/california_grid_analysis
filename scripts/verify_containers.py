"""Prepare disposable synthetic Compose inputs; never acquires live data."""

import base64
import secrets
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from california_grid.settings import AUTHORITIES


def prepare():
    root = Path(".artifacts/container-input")
    root.mkdir(parents=True, exist_ok=True)
    times = pd.date_range("2026-03-01", periods=72, freq="h", tz="UTC")
    frames = []
    for i, ba in enumerate(AUTHORITIES):
        demand = np.round(200 * (i + 1) + 40 * np.sin(np.arange(len(times)) * np.pi / 12), 2)
        frames.append(
            pd.DataFrame(
                {
                    "Balancing Authority": ba,
                    "UTC Time at End of Hour": times.astype(str),
                    "Demand (MW)": demand,
                    "Demand Forecast (MW)": demand + 2,
                    "Net Generation (MW)": demand - 10,
                    "Total Interchange (MW)": -10,
                }
            )
        )
    pd.concat(frames).to_csv(root / "fixture.csv", index=False)
    app, metadata = secrets.token_hex(16), secrets.token_hex(16)
    values = {
        "POSTGRES_PASSWORD": secrets.token_hex(16),
        "GRID_DB_PASSWORD": app,
        "AIRFLOW_DB_PASSWORD": metadata,
        "GRID_DATABASE_URL": f"postgresql+psycopg2://grid:{app}@database:5432/grid",
        "AIRFLOW_DATABASE_URL": f"postgresql+psycopg2://airflow:{metadata}@database:5432/airflow",
        "AIRFLOW_ADMIN_PASSWORD": secrets.token_hex(16),
        "AIRFLOW_FERNET_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
        "AIRFLOW_WEBSERVER_SECRET_KEY": secrets.token_hex(32),
        "GRID_INPUT_CSV": "/inputs/fixture.csv",
        "GRID_CONTAINER_INPUT_DIR": str(root.resolve()),
        "EIA_API_KEY": "",
        "COMPOSE_PROJECT_NAME": "grid-phase1-verification",
    }
    path = Path(".artifacts/container.env")
    path.write_text("\n".join(f"{k}={v}" for k, v in values.items()) + "\n")
    path.chmod(0o600)
    print("Prepared synthetic inputs and private disposable credentials; no network data fetched")


if __name__ == "__main__":
    if sys.argv[1:] != ["prepare"]:
        raise SystemExit("Usage: python scripts/verify_containers.py prepare")
    prepare()
