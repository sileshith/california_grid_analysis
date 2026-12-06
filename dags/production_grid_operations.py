"""Production package adapter: isolated application environment and shared artifact pointers."""

import json
import os
import subprocess
import tempfile
from datetime import timedelta
from pathlib import Path

import pendulum
from airflow.decorators import dag, task


@dag(
    schedule="@daily",
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=5)},
    tags=["grid", "production-foundation"],
)
def production_grid_interval():
    @task
    def extract(**context):
        executable = os.getenv("GRID_EXECUTABLE", "/opt/grid/venv/bin/grid")
        root = Path(os.environ["GRID_WORKSPACE"]) / "task-results"
        root.mkdir(parents=True, exist_ok=True)
        # Run-specific pointer path; no shared /tmp names and no dataframe in XCom.
        folder = Path(tempfile.mkdtemp(prefix="extract-", dir=root))
        result = folder / "result.json"
        command = [
            executable,
            "stage",
            context["data_interval_start"].isoformat(),
            context["data_interval_end"].isoformat(),
            "--result",
            str(result),
        ]
        if os.getenv("GRID_INPUT_CSV"):
            command += ["--csv", os.environ["GRID_INPUT_CSV"]]
        subprocess.run(command, check=True)
        return json.loads(result.read_text())["folder"]

    @task
    def publish_interval(folder):
        subprocess.run(
            [os.getenv("GRID_EXECUTABLE", "/opt/grid/venv/bin/grid"), "publish", folder], check=True
        )
        return folder

    @task
    def review(folder):
        subprocess.run(
            [os.getenv("GRID_EXECUTABLE", "/opt/grid/venv/bin/grid"), "review", folder], check=True
        )

    review(publish_interval(extract()))


production_dag = production_grid_interval()
