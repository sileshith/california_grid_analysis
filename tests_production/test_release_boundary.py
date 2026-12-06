import hashlib
import json
from pathlib import Path


def test_frozen_research_files_are_unmodified():
    root = Path(__file__).resolve().parents[1]
    freeze = json.loads((root / "config/frozen_benchmark.json").read_text())
    for name, relative in {
        "holdout.json": "config/holdout.json",
        "benchmark.py": "src/benchmark.py",
        "quality_audit.py": "src/quality_audit.py",
        "benchmark_sources.json": "data/manifest/benchmark_sources.json",
    }.items():
        assert hashlib.sha256((root / relative).read_bytes()).hexdigest() == freeze["hashes"][name]
