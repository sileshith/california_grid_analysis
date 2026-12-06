# Production foundation — Phase 1

This additive operational path follows the accepted v1.0.0 portfolio release. Frozen
source/config hashes, metrics, report, replay requirements and tags remain reference
evidence. No model is promoted, no cloud resources are provisioned, and installation
or verification does not download bulk datasets.

## Installation and configuration

Use Python 3.11 or 3.12. `make install-production` creates `.venv-production`, installs
hash-locked dependencies and the editable `california_grid` package. The legacy `.venv`
and release requirements are unchanged. `make verify-production` tests the installed
CLI, configuration, source snapshots, SQLite transactions, redaction and Tableau artifacts,
then builds a distributable wheel. Container checks run on the Docker-capable CI runner.

```bash
make install-production
make verify-production
.venv-production/bin/grid --config configs/config.yaml config
.venv-production/bin/grid --config configs/config.yaml stage START_UTC END_UTC --csv SOURCE.csv
.venv-production/bin/grid --config configs/config.yaml review STAGED_FOLDER
GRID_DATABASE_URL='sqlite:///.artifacts/production/local.db' .venv-production/bin/grid publish STAGED_FOLDER
```

The placeholders deliberately require an explicit data window. Intervals are half-open
`[start, end)`, timezone-aware and hour-aligned. Omitting `--csv` requests the EIA API
and requires `EIA_API_KEY`; all verification uses synthetic fixtures. Acquisition time
does not establish original source publication time.

Precedence: packaged defaults < YAML < explicit `--env-file` < environment < `--workspace`.
Dotenv is not auto-discovered and does not interpolate variables. Relative YAML workspace
paths resolve against the config file, not the caller's working directory. Child paths
must stay inside the workspace. `grid config` never prints connection URLs or API keys.
The installed defaults do not require the repository to be present.

The operational dependency set is separate from replay: SQLAlchemy 2 and compatible
pandas are installed without training libraries or Airflow. It does not reinterpret
the frozen study. `make lock-production` recompiles hash locks after intentional pin changes.

## Containers

Copy `.env.example` to `.env`, replace example credentials, and generate a Fernet key
using a trusted installation of `cryptography.fernet.Fernet.generate_key()`. Match database
passwords to their URLs and URL-encode them where necessary. Bootstrap credentials only
initialize an empty database volume.

```bash
docker compose --profile tools build app
docker compose --profile tools run --rm app config
docker compose --profile airflow up --build -d
docker compose --profile airflow exec airflow-scheduler airflow dags list-import-errors
docker compose --profile airflow exec airflow-scheduler airflow dags test production_grid_interval LOGICAL_DATE
docker compose --profile airflow down
```

The UI binds to localhost:8080 with user `gridadmin`. This is a local integration
demonstration, not an internet-facing production deployment. PostgreSQL separates `grid`
and `airflow` users/databases. The Airflow image keeps its own dependency environment;
tasks invoke the installed application in `/opt/grid/venv`. Only the new operational
DAG is included. XCom carries artifact pointers; artifacts reside on a shared volume.
DAGs start paused. Set `GRID_INPUT_CSV` to `/inputs/FILE.csv` for offline execution.
The build allowlist excludes data, secrets, Git history and protected local folders.

The old Compose file remains available in v1.0.0 history. Its scheduler is not reused.
No FastAPI server is claimed in Phase 1; serving belongs to Phase 3.

## Semantics and remaining limits

`review` is retrospective: peak/min-max normalization uses the selected interval, and
the output manifest records that window and rule version. Changing the window changes
the score. These scores do not measure available capacity or emergency probability.
The 90/75 review thresholds and 0.50/0.30/0.20 composite weights are retained on complete
positive observations. Missing forecast/import components now remain missing; undefined
scores are `Unavailable`. Historical reference results are not rewritten.

Exports retain UTC keys to distinguish repeated Pacific hours. Four CSVs and a digest
manifest publish together into a versioned directory. The legacy reporting loader and
SQL remain historical, including their PostgreSQL compatibility limitations; new
publication uses the transactional interval store. Migrations, Pandera, model artifacts,
MLflow, serving and drift monitoring are later phases. Prophet replay remains unresolved.

## Compute and proposed original study

Use the local machine for this foundation and fixtures. Use ASU Sol CPU jobs/job arrays
for later repeated chronological backtests. A first profiling job might request 8 CPUs,
32 GB and one hour, then right-size from measured runtime and memory. That is a starting
request, not a benchmark or a claim about account quota. GPUs/Spark are not prerequisites.

Reserve the remaining GCP credits for a short deployment demonstration later. Dataproc
is not justified without a measured distributed workload. Check credit scope/expiry and
costs before provisioning. Ordinary budget alerts do not cap spend; supported spend caps
and workload limits require explicit configuration.

Proposed study: **weather-aware operator benchmarking under data revisions**. Test only
issue-time-available weather forecasts, retain operator comparators, and measure whether
revisions change forecast rankings or review queues. Start with five California authorities;
expand nationally only after definitions, coverage and resource use are measured. Current
historical downloads cannot prove past publication availability; prospective snapshots
strengthen that claim. This is a research proposal, not a claim of novelty or a guarantee
of outperforming operators. Acquisition and experiments beyond fixtures are outside Phase 1.

Sources: [ASU resources](https://docs.rc.asu.edu/requesting-resources/),
[Google Spark pricing](https://cloud.google.com/dataproc/pricing),
[Billing budgets](https://docs.cloud.google.com/billing/docs/how-to/budgets),
[Airflow installation](https://airflow.apache.org/docs/apache-airflow/2.10.5/installation/installing-from-pypi.html).
