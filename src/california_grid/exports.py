"""Versioned Tableau artifacts for retrospective interval review."""

import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path

import pandas as pd

from . import __version__
from .storage import read_stage
from .transforms import calculate_grid_stress_index, transform_energy_metrics

DETAIL_COLS = [
    "utc_time",
    "balancing_authority",
    "local_time_pacific",
    "local_date",
    "local_hour",
    "day_of_week",
    "month",
    "is_weekend",
    "demand_mw",
    "demand_forecast_mw",
    "forecast_error_mw",
    "abs_forecast_error_mw",
    "forecast_error_pct",
    "net_generation_mw",
    "total_interchange_mw",
    "net_import_mw",
    "import_reliance_ratio",
    "normalized_demand",
    "stress_index",
    "review_priority",
    "peak_demand_mw",
    "grid_stress_composite",
    "grid_stress_level",
]


def export_tableau_data(df, export_dir=None):
    """
    Export four Tableau-ready CSV files from the scored grid DataFrame.

    Parameters
    ----------
    df : pd.DataFrame
        Scored California grid DataFrame (output of calculate_grid_stress_index).
    export_dir : str, optional
        Destination directory. Defaults to outputs/tableau_exports/.

    Returns
    -------
    list[str]
        List of file paths for all exported files.
    """
    if export_dir is None:
        raise ValueError("An explicit export directory is required")
    os.makedirs(export_dir, exist_ok=True)

    exported = []

    # Add time features for dashboard filtering and analysis
    df_export = df.copy()
    df_export["local_date"] = df_export["local_time_pacific"].dt.date
    df_export["local_hour"] = df_export["local_time_pacific"].dt.hour
    df_export["day_of_week"] = df_export["local_time_pacific"].dt.day_name()
    df_export["month"] = df_export["local_time_pacific"].dt.month
    df_export["is_weekend"] = df_export["local_time_pacific"].dt.dayofweek.isin([5, 6])

    detail_cols_available = [c for c in DETAIL_COLS if c in df_export.columns]

    # 1. Full hourly detail — primary dashboard data source
    detail_path = os.path.join(export_dir, "california_grid_dashboard_ready.csv")
    df_export[detail_cols_available].to_csv(detail_path, index=False)
    exported.append(detail_path)
    print(f"[export] {len(df):,} rows -> {os.path.basename(detail_path)}")

    # 2. Monthly summary — one row per authority per calendar month
    df_m = df_export.copy()
    df_m["year_month"] = df_m["local_time_pacific"].dt.strftime("%Y-%m")
    monthly = (
        df_m.groupby(["balancing_authority", "year_month"])
        .agg(
            avg_demand_mw=("demand_mw", "mean"),
            max_demand_mw=("demand_mw", "max"),
            min_demand_mw=("demand_mw", "min"),
            avg_stress_index=("stress_index", "mean"),
            max_stress_index=("stress_index", "max"),
            total_hours=("demand_mw", "count"),
            high_priority_hours=("review_priority", lambda x: (x == "High Review Priority").sum()),
            medium_priority_hours=(
                "review_priority",
                lambda x: (x == "Medium Review Priority").sum(),
            ),
            low_priority_hours=("review_priority", lambda x: (x == "Low Review Priority").sum()),
        )
        .round(2)
        .reset_index()
    )
    monthly_path = os.path.join(export_dir, "california_grid_monthly_summary.csv")
    monthly.to_csv(monthly_path, index=False)
    exported.append(monthly_path)
    print(f"[export] {len(monthly)} rows -> {os.path.basename(monthly_path)}")

    # 3. Hourly risk summary — hour-of-day demand and stress profile
    df_h = df_export.copy()
    df_h["hour_of_day"] = df_h["local_time_pacific"].dt.hour
    hourly_risk = (
        df_h.groupby(["balancing_authority", "hour_of_day"])
        .agg(
            avg_demand_mw=("demand_mw", "mean"),
            max_demand_mw=("demand_mw", "max"),
            avg_stress_index=("stress_index", "mean"),
            max_stress_index=("stress_index", "max"),
            total_observations=("demand_mw", "count"),
            high_priority_count=("review_priority", lambda x: (x == "High Review Priority").sum()),
            medium_priority_count=(
                "review_priority",
                lambda x: (x == "Medium Review Priority").sum(),
            ),
            low_priority_count=("review_priority", lambda x: (x == "Low Review Priority").sum()),
        )
        .round(2)
        .reset_index()
    )
    hourly_path = os.path.join(export_dir, "california_grid_hourly_risk_summary.csv")
    hourly_risk.to_csv(hourly_path, index=False)
    exported.append(hourly_path)
    print(f"[export] {len(hourly_risk)} rows -> {os.path.basename(hourly_path)}")

    # 4. High-priority review queue — filtered view for the triage tab
    hp = df_export[df_export["review_priority"] == "High Review Priority"].copy()
    hp_path = os.path.join(export_dir, "high_priority_review_queue.csv")
    hp[detail_cols_available].to_csv(hp_path, index=False)
    exported.append(hp_path)
    print(f"[export] {len(hp)} high-priority rows -> {os.path.basename(hp_path)}")

    return exported


def export_review(folder, settings):
    meta, records = read_stage(folder)
    raw = pd.DataFrame(records)
    raw["utc_time"] = pd.to_datetime(raw.utc_time, utc=True)
    # The preserved transform accepts canonical columns as well as original source names.
    frame = calculate_grid_stress_index(transform_energy_metrics(raw))
    root = settings.path("exports")
    root.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256((meta["sha256"] + __version__ + "retrospective-v1").encode()).hexdigest()
    target = root / key
    temporary = Path(tempfile.mkdtemp(prefix=".review-", dir=root))
    temporary.chmod(0o2775)
    try:
        paths = export_tableau_data(frame, export_dir=temporary)
        manifest = {
            "package_version": __version__,
            "mode": "retrospective-v1",
            "normalization_start": meta["start"],
            "normalization_end": meta["end"],
            "source_sha256": meta["source_sha256"],
            "stage_sha256": meta["sha256"],
            "files": {
                Path(p).name: hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in paths
            },
        }
        (temporary / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        if target.exists():
            if json.loads((target / "manifest.json").read_text()) != manifest:
                raise ValueError("Existing export artifact differs; refusing to overwrite")
            for name, digest in manifest["files"].items():
                if hashlib.sha256((target / name).read_bytes()).hexdigest() != digest:
                    raise ValueError("Existing export artifact was modified")
        else:
            temporary.rename(target)
        return target
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
