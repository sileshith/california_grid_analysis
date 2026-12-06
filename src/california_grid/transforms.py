"""Retrospective reporting rules, ported from the accepted release, not day-ahead features."""

import pandas as pd

CALIFORNIA_AUTHORITIES = ["BANC", "CISO", "IID", "LDWP", "TIDC"]

COLUMN_NAME_FIXES = {
    "Net Generation (MW) from Solar witho Integrated Battery Storage (Adjusted)": "Net Generation (MW) from Solar without Integrated Battery Storage (Adjusted)",
}

COLUMN_RENAME_MAP = {
    "Balancing Authority": "balancing_authority",
    "UTC Time at End of Hour": "utc_time",
    "Demand Forecast (MW)": "demand_forecast_mw",
    "Demand (MW)": "demand_mw",
    "Net Generation (MW)": "net_generation_mw",
    "Total Interchange (MW)": "total_interchange_mw",
}


def transform_energy_metrics(df):
    """
    Clean and transform the raw EIA-930 DataFrame into a California-only
    operational metrics dataset with engineered features.

    Parameters
    ----------
    df : pd.DataFrame
        Raw EIA-930 DataFrame (output of validate_grid_data).

    Returns
    -------
    pd.DataFrame
        California-only DataFrame with the renamed core columns plus engineered
        operational metrics: forecast error (forecast_error_mw,
        abs_forecast_error_mw, forecast_error_pct), generation_demand_gap_mw,
        import_pressure_mw, net_import_mw, import_reliance_ratio, and the
        per-authority capacity-normalization fields (ba_min_demand_mw,
        ba_max_demand_mw, normalized_demand).
    """
    # Fix known source column-name typo
    df = df.rename(columns=COLUMN_NAME_FIXES)

    # Rename core columns to snake_case and keep only what we need
    df = df.rename(columns=COLUMN_RENAME_MAP)
    core_cols = list(COLUMN_RENAME_MAP.values())
    available_cols = [c for c in core_cols if c in df.columns]
    df = df[available_cols].copy()

    # Drop rows with missing authority or demand (cannot score them)
    df = df.dropna(subset=["balancing_authority", "demand_mw"])

    # Remove duplicates on authority + timestamp
    df = df.drop_duplicates(subset=["balancing_authority", "utc_time"])

    # Filter to California balancing authorities
    df = df[df["balancing_authority"].isin(CALIFORNIA_AUTHORITIES)].copy()

    # Convert UTC to Pacific Time (handles PST/PDT automatically)
    df["utc_time"] = pd.to_datetime(df["utc_time"], utc=True)
    df["local_time_pacific"] = df["utc_time"].dt.tz_convert("America/Los_Angeles")

    # Feature engineering - forecast error
    df["forecast_error_mw"] = df["demand_mw"] - df["demand_forecast_mw"]
    df["abs_forecast_error_mw"] = df["forecast_error_mw"].abs()
    df["forecast_error_pct"] = (
        df["abs_forecast_error_mw"] / df["demand_mw"].replace(0, pd.NA)
    ).clip(lower=0, upper=1.0)

    # Feature engineering - generation and interchange
    df["generation_demand_gap_mw"] = df["demand_mw"] - df["net_generation_mw"]
    # import_pressure: positive when demand exceeds local generation (must import)
    df["import_pressure_mw"] = df["generation_demand_gap_mw"].clip(lower=0)

    # Feature engineering - import reliance (Step 14)
    # Negative interchange means imports; positive means exports
    df["net_import_mw"] = -df["total_interchange_mw"]
    df["import_reliance_ratio"] = (
        df["net_import_mw"].clip(lower=0) / df["demand_mw"].replace(0, pd.NA)
    ).clip(lower=0, upper=1.0)

    # Feature engineering - capacity normalization (Step 12)
    # Calculate min/max demand per authority for normalization
    ba_demand_stats = (
        df.groupby("balancing_authority")["demand_mw"]
        .agg(ba_min_demand_mw="min", ba_max_demand_mw="max")
        .reset_index()
    )
    df = df.merge(ba_demand_stats, on="balancing_authority", how="left")

    # Normalized demand: 0 = at minimum, 1 = at maximum for this authority
    demand_range = df["ba_max_demand_mw"] - df["ba_min_demand_mw"]
    df["normalized_demand"] = (
        ((df["demand_mw"] - df["ba_min_demand_mw"]) / demand_range.replace(0, pd.NA))
        .fillna(0)
        .clip(lower=0, upper=1.0)
    )

    print(
        f"[transform] {len(df):,} rows | "
        f"{df['balancing_authority'].nunique()} CA authorities | "
        f"date range: {df['local_time_pacific'].min().date()} to {df['local_time_pacific'].max().date()}"
    )
    return df.reset_index(drop=True)


HIGH_PRIORITY_THRESHOLD = 90.0

MEDIUM_PRIORITY_THRESHOLD = 75.0


def calculate_grid_stress_index(df):
    """
    Add stress_index, peak_demand_mw, review_priority, and composite stress metrics.

    Parameters
    ----------
    df : pd.DataFrame
        Transformed California grid DataFrame (output of transform_energy_metrics).

    Returns
    -------
    pd.DataFrame
        Input DataFrame with stress scoring columns:
        - peak_demand_mw: observed peak for each authority
        - stress_index: 0-100 scale (demand / peak × 100)
        - review_priority: High/Medium/Low classification
        - grid_stress_composite: 0-1 weighted composite index
        - grid_stress_level: Low/Moderate/Elevated/High classification
    """
    # Observed peak demand per balancing authority over the full dataset window
    peak_demand = (
        df.groupby("balancing_authority")["demand_mw"].max().rename("peak_demand_mw").reset_index()
    )
    df = df.merge(peak_demand, on="balancing_authority", how="left")

    # Stress Index: demand as a percentage of observed peak (0-100 scale)
    df["stress_index"] = (df["demand_mw"] / df["peak_demand_mw"] * 100).round(2)

    # Review priority classification (based on 0-100 stress_index)
    df["review_priority"] = df["stress_index"].apply(_classify_priority)

    # Composite Grid Stress Index (Step 15) - weighted 0-1 scale
    # Normalize import reliance (already 0-1 from transform step)
    df["normalized_import_reliance"] = df["import_reliance_ratio"].clip(0, 1.0)

    # Normalize forecast shock (forecast_error_pct already 0-1 from transform step)
    df["normalized_forecast_shock"] = df["forecast_error_pct"].clip(0, 1.0)

    # Weighted composite: 50% demand + 30% import + 20% forecast
    df["grid_stress_composite"] = (
        (
            0.50 * df["normalized_demand"]
            + 0.30 * df["normalized_import_reliance"]
            + 0.20 * df["normalized_forecast_shock"]
        )
        .clip(0, 1.0)
        .round(4)
    )

    # Grid stress level classification (0-1 scale)
    df["grid_stress_level"] = df["grid_stress_composite"].apply(_classify_stress_level)

    high_count = (df["review_priority"] == "High Review Priority").sum()
    med_count = (df["review_priority"] == "Medium Review Priority").sum()
    elevated_count = (df["grid_stress_level"] == "Elevated").sum()
    high_stress_count = (df["grid_stress_level"] == "High").sum()
    print(
        f"[stress_index] Scored {len(df):,} hours | "
        f"Review Priority - High: {high_count} | Medium: {med_count} | "
        f"Low: {len(df) - high_count - med_count}"
    )
    print(
        f"[stress_composite] Stress Level - High: {high_stress_count} | "
        f"Elevated: {elevated_count} | "
        f"Moderate: {((df['grid_stress_level'] == 'Moderate').sum())} | "
        f"Low: {((df['grid_stress_level'] == 'Low').sum())}"
    )
    return df


def _classify_priority(stress_index):
    """Return review priority label based on stress index value (0-100 scale)."""
    if pd.isna(stress_index):
        return "Unavailable"
    if stress_index >= HIGH_PRIORITY_THRESHOLD:
        return "High Review Priority"
    elif stress_index >= MEDIUM_PRIORITY_THRESHOLD:
        return "Medium Review Priority"
    else:
        return "Low Review Priority"


def _classify_stress_level(composite_score):
    """Return stress level label based on composite score (0-1 scale)."""
    if pd.isna(composite_score):
        return "Unavailable"
    if composite_score >= 0.75:
        return "High"
    elif composite_score >= 0.50:
        return "Elevated"
    elif composite_score >= 0.25:
        return "Moderate"
    else:
        return "Low"
