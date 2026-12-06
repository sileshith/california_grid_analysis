"""Interval-specific artifacts and transactional revision-preserving publication."""

import hashlib
import json
import math
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text

from .ingestion import COLUMNS, fetch, source_archive, utc_bounds

DDL = [
    "CREATE TABLE IF NOT EXISTS grid_revisions (ba TEXT, utc_hour TEXT, digest TEXT, "
    "payload TEXT NOT NULL, PRIMARY KEY(ba,utc_hour,digest))",
    "CREATE TABLE IF NOT EXISTS grid_current (ba TEXT, utc_hour TEXT, vintage TEXT NOT NULL, "
    "digest TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(ba,utc_hour))",
    "CREATE TABLE IF NOT EXISTS grid_publications (batch TEXT, vintage TEXT, source TEXT, "
    "interval_start TEXT, interval_end TEXT, rows_published INTEGER, PRIMARY KEY(batch,vintage))",
]


def stage(settings, start, end, csv=None):
    lo, hi = utc_bounds(start, end)
    if csv:
        source_digest = source_archive(csv, settings.path("raw"))
        # Read the hashed archived copy, so a mutable input cannot change between hashing and parsing.
        source = settings.path("raw") / source_digest / Path(csv).name
        data = pd.read_csv(source, usecols=lambda col: col in COLUMNS, low_memory=False)
        kind = "archive"
    else:
        data, source_digest = fetch(settings, lo, hi)
        kind = "api"
    # This is completed acquisition, not the source's original publication time.
    retrieved = datetime.now(timezone.utc).isoformat()
    data = data.rename(columns=COLUMNS)
    required = [
        "balancing_authority",
        "utc_time",
        "demand_mw",
        "demand_forecast_mw",
        "net_generation_mw",
        "total_interchange_mw",
    ]
    if not set(required).issubset(data):
        raise ValueError("Source is missing required columns")
    data["utc_time"] = pd.to_datetime(data.utc_time, utc=True, format="mixed", errors="raise")
    if data.utc_time.isna().any():
        raise ValueError("Missing UTC interval keys")
    data = data[
        data.balancing_authority.isin(settings.authorities)
        & data.utc_time.ge(lo)
        & data.utc_time.lt(hi)
    ].copy()
    data = data.sort_values(["balancing_authority", "utc_time"])
    expected = len(pd.date_range(lo, hi, freq="h", inclusive="left")) * len(settings.authorities)
    for col in set(data) - {"balancing_authority", "utc_time"}:
        data[col] = pd.to_numeric(data[col], errors="raise")
        if data[col].dropna().map(lambda v: not math.isfinite(v)).any():
            raise ValueError("Nonfinite source measurements")
    if (
        len(data) != expected
        or data.duplicated(["balancing_authority", "utc_time"]).any()
        or data.demand_mw.isna().any()
        or data.utc_time.ne(data.utc_time.dt.floor("h")).any()
    ):
        raise ValueError("Incomplete or conflicting authority-hour coverage")
    settings.path("stage").mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="interval-", dir=settings.path("stage")))
    folder.chmod(0o2775)
    data.to_json(folder / "rows.json", orient="records", date_format="iso", double_precision=15)
    meta = {
        "start": lo.isoformat(),
        "end": hi.isoformat(),
        "source": kind,
        "retrieved": retrieved,
        "source_sha256": source_digest,
        "rows": len(data),
        "sha256": hashlib.sha256((folder / "rows.json").read_bytes()).hexdigest(),
    }
    (folder / "manifest.json").write_text(json.dumps(meta, indent=2) + "\n")
    return folder


def read_stage(folder):
    folder = Path(folder)
    meta = json.loads((folder / "manifest.json").read_text())
    blob = (folder / "rows.json").read_bytes()
    if hashlib.sha256(blob).hexdigest() != meta["sha256"]:
        raise ValueError("Changed staged payload")
    records = json.loads(blob)
    if len(records) != meta["rows"] or not records:
        raise ValueError("Changed staged row count")
    return meta, records


def publish(folder, database_url, *, fail=False):
    if not database_url:
        raise ValueError("GRID_DATABASE_URL is required for publication")
    meta, records = read_stage(folder)
    rows = []
    for record in records:
        payload = json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False)
        rows.append(
            dict(
                ba=record["balancing_authority"],
                utc=record["utc_time"],
                payload=payload,
                digest=hashlib.sha256(payload.encode()).hexdigest(),
                vintage=meta["retrieved"],
            )
        )
    engine = create_engine(database_url, hide_parameters=True)
    try:
        with engine.begin() as conn:
            for stmt in DDL:
                conn.execute(text(stmt))
            conn.execute(
                text(
                    "INSERT INTO grid_revisions VALUES (:ba,:utc,:digest,:payload) "
                    "ON CONFLICT (ba,utc_hour,digest) DO NOTHING"
                ),
                rows,
            )
            if fail:
                raise RuntimeError("Injected publication failure")
            conn.execute(
                text(
                    "INSERT INTO grid_current VALUES (:ba,:utc,:vintage,:digest,:payload) "
                    "ON CONFLICT (ba,utc_hour) DO UPDATE SET digest=excluded.digest,"
                    "payload=excluded.payload,vintage=excluded.vintage "
                    "WHERE grid_current.vintage < excluded.vintage"
                ),
                rows,
            )
            conn.execute(
                text(
                    "INSERT INTO grid_publications VALUES "
                    "(:sha256,:retrieved,:source,:start,:end,:rows) "
                    "ON CONFLICT (batch,vintage) DO NOTHING"
                ),
                meta,
            )
    finally:
        engine.dispose()
    return {k: meta[k] for k in ("start", "end", "rows", "sha256")}
