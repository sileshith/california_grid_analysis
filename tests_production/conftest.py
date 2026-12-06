import numpy as np
import pandas as pd
import pytest

from california_grid.settings import AUTHORITIES, load_settings


@pytest.fixture
def settings(tmp_path):
    return load_settings(workspace=tmp_path / "workspace", environ={})


@pytest.fixture
def source(tmp_path):
    times = pd.date_range("2026-03-01", periods=72, freq="h", tz="UTC")
    parts = []
    for i, ba in enumerate(AUTHORITIES):
        demand = np.round(200 * (i + 1) + 40 * np.sin(np.arange(len(times)) * np.pi / 12), 2)
        parts.append(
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
    path = tmp_path / "source.csv"
    pd.concat(parts, ignore_index=True).to_csv(path, index=False)
    return path
