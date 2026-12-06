PYTHON ?= python3
.PHONY: demo report figures

demo:
	$(PYTHON) -m src.demo

figures:
	$(PYTHON) -m src.make_figures

report:
	$(PYTHON) -m src.build_pdf

PROD_PYTHON = .venv-production/bin/python
.PHONY: install-production test-production verify-production lock-production

install-production:
	$(PYTHON) -m venv .venv-production
	$(PROD_PYTHON) -m pip install --require-hashes -r requirements/build.lock
	$(PROD_PYTHON) -m pip install --require-hashes -r requirements/development.lock
	$(PROD_PYTHON) -m pip install --no-deps --no-build-isolation -e .

test-production:
	$(PROD_PYTHON) -m pytest -c pyproject.toml

verify-production: test-production
	$(PROD_PYTHON) -m ruff check src/california_grid tests_production dags/production_grid_operations.py
	$(PROD_PYTHON) -m build --no-isolation

lock-production:
	UV_CACHE_DIR=.uv-cache uv pip compile --universal --python-version 3.11 --generate-hashes pyproject.toml -o requirements/production.lock
	UV_CACHE_DIR=.uv-cache uv pip compile --universal --python-version 3.11 --extra dev --generate-hashes pyproject.toml -o requirements/development.lock
	UV_CACHE_DIR=.uv-cache uv pip compile --universal --python-version 3.11 --generate-hashes requirements/build.in -o requirements/build.lock
