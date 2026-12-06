FROM python:3.11.14-slim-bookworm AS wheel
WORKDIR /build
COPY requirements/build.lock /tmp/build.lock
RUN pip install --no-cache-dir --require-hashes -r /tmp/build.lock
COPY pyproject.toml ./
COPY docs/production_phase1.md docs/production_phase1.md
COPY src/california_grid src/california_grid
RUN pip wheel --no-deps --no-build-isolation --wheel-dir /wheels .

FROM python:3.11.14-slim-bookworm AS runtime
COPY requirements/production.lock /tmp/production.lock
RUN pip install --no-cache-dir --require-hashes -r /tmp/production.lock
COPY --from=wheel /wheels /tmp/wheels
COPY docker/grid-entrypoint.sh /usr/local/bin/grid-entrypoint
RUN pip install --no-cache-dir --no-deps /tmp/wheels/*.whl \
    && useradd --uid 10001 --create-home grid \
    && mkdir -p /var/lib/grid && chown grid:root /var/lib/grid \
    && chmod 2775 /var/lib/grid && chmod 755 /usr/local/bin/grid-entrypoint
USER grid
ENV GRID_WORKSPACE=/var/lib/grid PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /var/lib/grid
ENTRYPOINT ["grid-entrypoint"]
CMD ["config"]

FROM apache/airflow:2.10.5-python3.11 AS airflow
# Airflow and application dependencies intentionally live in separate environments.
USER root
RUN python -m venv /opt/grid/venv && mkdir -p /var/lib/grid \
    && chown -R airflow:root /opt/grid /var/lib/grid && chmod 2775 /var/lib/grid
COPY requirements/production.lock /tmp/production.lock
RUN /opt/grid/venv/bin/pip install --no-cache-dir --require-hashes -r /tmp/production.lock
COPY --from=wheel /wheels /tmp/wheels
RUN /opt/grid/venv/bin/pip install --no-cache-dir --no-deps /tmp/wheels/*.whl
COPY --chown=airflow:root dags/production_grid_operations.py /opt/airflow/dags/production_grid_operations.py
USER airflow
ENV GRID_WORKSPACE=/var/lib/grid PYTHONDONTWRITEBYTECODE=1
