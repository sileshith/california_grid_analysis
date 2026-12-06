import json
from dataclasses import replace

import pandas as pd
import pytest

from california_grid.ingestion import fetch, normalize, utc_bounds


def observations():
    return [
        {
            "respondent": "CISO",
            "period": "2026-03-01T00",
            "type": kind,
            "value": "100" if kind == "D" else None,
        }
        for kind in ("D", "DF", "NG", "TI")
    ]


def test_null_fields_survive_pivot():
    frame = normalize(observations())
    assert len(frame) == 1
    assert frame["Demand Forecast (MW)"].isna().all()
    assert str(frame["UTC Time at End of Hour"].dt.tz) == "UTC"


def test_duplicate_measurements_are_not_silently_collapsed():
    rows = observations()
    with pytest.raises(ValueError, match="Duplicate"):
        normalize(rows + [rows[0]])


@pytest.mark.parametrize(
    "start,end",
    [
        ("2026-03-01", "2026-03-02"),
        ("2026-03-01T00:30Z", "2026-03-02T00:30Z"),
        ("2026-03-02T00:00Z", "2026-03-01T00:00Z"),
    ],
)
def test_invalid_interval_boundaries(start, end):
    with pytest.raises(ValueError):
        utc_bounds(start, end)


class Session:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def mount(self, *args):
        pass

    def get(self, url, **kwargs):
        self.calls.append(kwargs["params"])
        return next(self.responses)


class Response:
    def __init__(self, rows, ok=True):
        self.ok = ok
        self.rows = rows

    def json(self):
        return {"request": {"api_key": "dummy-secret"}, "response": {"data": self.rows}}


def test_pagination_archival_and_bounded_requests(settings, monkeypatch):
    s = replace(settings, api_key="dummy-secret", page_size=2)
    rows = observations()
    session = Session([Response(rows[:2]), Response(rows[2:]), Response([])])
    monkeypatch.setattr("california_grid.ingestion.requests.Session", lambda: session)
    frame, digest = fetch(s, *utc_bounds("2026-03-01T00:00Z", "2026-03-02T00:00Z"))
    assert len(frame) == 1
    assert [dict(call)["offset"] for call in session.calls] == [0, 2, 4]
    snapshot = s.path("raw") / digest / "api-measurements.json"
    assert "dummy-secret" not in snapshot.read_text()
    assert len(json.loads(snapshot.read_text())) == 3


def test_echoed_error_body_never_exposes_key(settings, monkeypatch):
    response = Response([], ok=False)
    response.text = "api_key=dummy-secret"
    monkeypatch.setattr("california_grid.ingestion.requests.Session", lambda: Session([response]))
    with pytest.raises(ValueError) as error:
        fetch(
            replace(settings, api_key="dummy-secret"),
            pd.Timestamp("2026-03-01T00:00Z"),
            pd.Timestamp("2026-03-02T00:00Z"),
        )
    assert "dummy-secret" not in str(error.value)


def test_max_pages_prevents_unbounded_import(settings, monkeypatch):
    s = replace(settings, api_key="dummy", page_size=1, max_pages=1)
    monkeypatch.setattr(
        "california_grid.ingestion.requests.Session",
        lambda: Session([Response(observations()[:1])]),
    )
    with pytest.raises(ValueError, match="max_pages"):
        fetch(s, *utc_bounds("2026-03-01T00:00Z", "2026-03-02T00:00Z"))
