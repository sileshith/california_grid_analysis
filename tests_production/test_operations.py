import hashlib
import json

import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from california_grid.exports import export_review
from california_grid.storage import publish, read_stage, stage
from california_grid.transforms import _classify_priority, _classify_stress_level

START, END = "2026-03-01T00:00Z", "2026-03-02T00:00Z"


def test_stage_snapshot_and_unique_artifacts(settings, source):
    one = stage(settings, START, END, source)
    two = stage(settings, START, END, source)
    assert one != two
    meta, records = read_stage(one)
    assert meta["rows"] == len(records) == 120
    assert meta["source_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert meta["sha256"] == read_stage(two)[0]["sha256"]
    assert (settings.path("raw") / meta["source_sha256"] / source.name).exists()


@pytest.mark.parametrize("corruption", ["duplicate", "missing", "infinite"])
def test_interval_rejects_incomplete_or_invalid_payload(settings, source, corruption):
    frame = pd.read_csv(source)
    if corruption == "duplicate":
        frame = pd.concat([frame, frame.iloc[[0]]])
    elif corruption == "missing":
        frame = frame.iloc[1:]
    else:
        frame.loc[0, "Demand (MW)"] = float("inf")
    frame.to_csv(source, index=False)
    with pytest.raises(ValueError):
        stage(settings, START, END, source)


def test_changed_stage_cannot_publish(settings, source, tmp_path):
    folder = stage(settings, START, END, source)
    (folder / "rows.json").write_text("[]")
    with pytest.raises(ValueError, match="Changed"):
        publish(folder, "sqlite:///" + str(tmp_path / "store.db"))


def exercise_transactions(settings, source, url):
    one = stage(settings, START, END, source)
    publish(one, url)
    publish(one, url)
    engine = create_engine(url)

    def counts():
        with engine.connect() as c:
            return [
                c.scalar(text("SELECT COUNT(*) FROM " + table))
                for table in ("grid_current", "grid_revisions")
            ]

    assert counts() == [120, 120]
    two = stage(settings, END, "2026-03-03T00:00Z", source)
    with pytest.raises(RuntimeError, match="Injected"):
        publish(two, url, fail=True)
    assert counts() == [120, 120]
    publish(two, url)
    assert counts() == [240, 240]
    frame = pd.read_csv(source)
    frame.loc[0, "Demand (MW)"] += 1
    frame.to_csv(source, index=False)
    revised = stage(settings, START, END, source)
    publish(revised, url)
    assert counts() == [240, 241]
    publish(one, url)
    with engine.connect() as c:
        payload = c.scalar(
            text(
                "SELECT payload FROM grid_current WHERE ba='BANC' "
                "AND utc_hour LIKE '2026-03-01T00:%'"
            )
        )
    assert json.loads(payload)["demand_mw"] == frame.iloc[0]["Demand (MW)"]
    engine.dispose()


def test_sqlite_atomic_revisions_and_stale_replay(settings, source, tmp_path):
    exercise_transactions(settings, source, "sqlite:///" + str(tmp_path / "store.db"))


def test_review_export_semantics_and_idempotency(settings, source):
    folder = stage(settings, START, END, source)
    dest = export_review(folder, settings)
    assert export_review(folder, settings) == dest
    manifest = json.loads((dest / "manifest.json").read_text())
    assert len(manifest["files"]) == 4
    data = pd.read_csv(dest / "california_grid_dashboard_ready.csv")
    expected = (100 * data.demand_mw / data.peak_demand_mw).round(2)
    pd.testing.assert_series_equal(data.stress_index, expected, check_names=False)
    expected_composite = (
        (
            0.5 * data.normalized_demand
            + 0.3 * data.import_reliance_ratio
            + 0.2 * data.forecast_error_pct
        )
        .clip(0, 1)
        .round(4)
    )
    pd.testing.assert_series_equal(
        data.grid_stress_composite, expected_composite, check_names=False
    )
    assert "utc_time" in data
    assert manifest["normalization_start"].startswith("2026-03-01")


def test_missing_components_are_unavailable(settings, source):
    frame = pd.read_csv(source)
    frame["Demand Forecast (MW)"] = float("nan")
    frame.to_csv(source, index=False)
    dest = export_review(stage(settings, START, END, source), settings)
    data = pd.read_csv(dest / "california_grid_dashboard_ready.csv")
    assert data.grid_stress_composite.isna().all()
    assert data.grid_stress_level.eq("Unavailable").all()
    assert _classify_priority(float("nan")) == "Unavailable"
    assert _classify_stress_level(float("nan")) == "Unavailable"


def test_edited_exports_are_not_overwritten(settings, source):
    folder = stage(settings, START, END, source)
    dest = export_review(folder, settings)
    (dest / "high_priority_review_queue.csv").write_text("tampered")
    with pytest.raises(ValueError, match="modified"):
        export_review(folder, settings)
