"""Bounded EIA acquisition with archived source data and credential-safe failures."""

import hashlib
import json
import shutil
import tempfile
from pathlib import Path

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

API_URL = "https://api.eia.gov/v2/electricity/rto/region-data/data/"
COLUMNS = {
    "Balancing Authority": "balancing_authority",
    "UTC Time at End of Hour": "utc_time",
    "Demand (MW)": "demand_mw",
    "Demand Forecast (MW)": "demand_forecast_mw",
    "Net Generation (MW)": "net_generation_mw",
    "Total Interchange (MW)": "total_interchange_mw",
}
TYPES = {
    "D": "Demand (MW)",
    "DF": "Demand Forecast (MW)",
    "NG": "Net Generation (MW)",
    "TI": "Total Interchange (MW)",
}
for original in ("Demand (MW)", "Net Generation (MW)", "Total Interchange (MW)"):
    for version in ("Adjusted", "Imputed"):
        COLUMNS[f"{original} ({version})"] = COLUMNS[original] + "_" + version.lower()


def utc_bounds(start, end):
    lo, hi = pd.Timestamp(start), pd.Timestamp(end)
    if any(t.tzinfo is None or t != t.floor("h") for t in (lo, hi)) or hi <= lo:
        raise ValueError("Expected increasing timezone-aware, hour-aligned interval boundaries")
    return lo.tz_convert("UTC"), hi.tz_convert("UTC")


def source_archive(path, root):
    path, root = Path(path), Path(root)
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    folder = root / digest
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / path.name
    if not target.exists():
        # Link only a complete, verified temporary copy into the content-addressed archive.
        fd, temporary = tempfile.mkstemp(dir=folder)
        import os

        os.close(fd)
        try:
            with Path(temporary).open("wb") as output, path.open("rb") as source:
                shutil.copyfileobj(source, output)
            with Path(temporary).open("rb") as snapshot:
                if hashlib.file_digest(snapshot, "sha256").hexdigest() != digest:
                    raise ValueError("Source changed during acquisition")
            Path(temporary).chmod(0o644)
            try:
                os.link(temporary, target)
            except FileExistsError:
                pass
        finally:
            Path(temporary).unlink(missing_ok=True)
    if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
        raise ValueError("Archived source digest mismatch")
    return digest


def normalize(rows):
    frame = pd.DataFrame(rows)
    required = {"respondent", "period", "type", "value"}
    if frame.empty or not required.issubset(frame):
        raise ValueError("EIA response has no usable measurement rows")
    frame = frame[frame.type.isin(TYPES)].copy()
    keys = ["respondent", "period", "type"]
    if frame.duplicated(keys).any():
        raise ValueError("Duplicate API measurement keys; preserve and investigate source data")
    frame["value"] = pd.to_numeric(frame.value, errors="raise")
    # Preserve all-null type columns and null observations rather than silently dropping them.
    wide = frame.pivot(index=["respondent", "period"], columns="type", values="value")
    wide = wide.reindex(columns=TYPES).reset_index()
    wide["period"] = pd.to_datetime(wide.period, format="%Y-%m-%dT%H", utc=True)
    return wide.rename(
        columns={"respondent": "Balancing Authority", "period": "UTC Time at End of Hour", **TYPES}
    )


def fetch(settings, lo, hi):
    if not settings.api_key:
        raise ValueError("EIA_API_KEY is required for API ingestion")
    retry = Retry(
        total=settings.retries,
        backoff_factor=1,
        respect_retry_after_header=True,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    rows, pages = [], []
    with requests.Session() as session:
        session.mount("https://", HTTPAdapter(max_retries=retry))
        for page in range(settings.max_pages):
            params = [
                ("api_key", settings.api_key),
                ("frequency", "hourly"),
                ("data[]", "value"),
                ("start", lo.strftime("%Y-%m-%dT%H")),
                ("end", (hi - pd.Timedelta(hours=1)).strftime("%Y-%m-%dT%H")),
                ("length", settings.page_size),
                ("offset", page * settings.page_size),
            ]
            for i, column in enumerate(("period", "respondent", "type")):
                params.extend([(f"sort[{i}][column]", column), (f"sort[{i}][direction]", "asc")])
            params.extend(("facets[respondent][]", ba) for ba in settings.authorities)
            params.extend(("facets[type][]", kind) for kind in TYPES)
            try:
                response = session.get(API_URL, params=params, timeout=settings.timeout_seconds)
                if not response.ok:
                    raise ValueError("EIA request failed (HTTP response body and URL redacted)")
                result = response.json()["response"]
                batch = result["data"]
                if not isinstance(batch, list):
                    raise ValueError("Expected EIA data list")
            except (requests.RequestException, ValueError, KeyError, TypeError):
                raise ValueError("EIA acquisition failed; request details redacted") from None
            # Archive returned measurements, not an envelope that may echo request credentials.
            pages.append({"offset": page * settings.page_size, "data": batch})
            rows.extend(batch)
            if len(batch) < settings.page_size:
                break
        else:
            raise ValueError("EIA acquisition reached max_pages; interval was not published")
    snapshot = json.dumps(pages, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    digest = hashlib.sha256(snapshot).hexdigest()
    folder = settings.path("raw") / digest
    folder.mkdir(parents=True, exist_ok=True)
    try:
        with (folder / "api-measurements.json").open("xb") as out:
            out.write(snapshot)
    except FileExistsError:
        if (folder / "api-measurements.json").read_bytes() != snapshot:
            raise ValueError("Archived API measurement digest mismatch") from None
    return normalize(rows), digest
