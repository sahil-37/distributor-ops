.DEFAULT_GOAL := help
.PHONY: help install dev demo demo-images excise-api web test test-fast test-web lint fmt build screenshots source upload clean

PY := ./.venv/bin/python
DEMO_DB ?= postgres://localhost/distributor_ops_demo

help:  ## list the commands
	@grep -E '^[a-z-]+:.*?##' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-12s\033[0m %s\n",$$1,$$2}'

install:  ## set up Python (.venv) and the web app (web/node_modules)
	python3 -m venv .venv
	./.venv/bin/pip install -q -e ".[dev]"
	./.venv/bin/playwright install chromium
	cd web && npm ci --no-audit --no-fund

dev:  ## run the platform: excise API on :8000 and the web app on :3000
	./scripts/dev.sh

demo: dev  ## same as dev; open http://localhost:3000/excise?sample=1

demo-images:  ## Product Images on a fictional catalogue (local Postgres; DEMO_DB=...)
	-createdb $(lastword $(subst /, ,$(DEMO_DB))) 2>/dev/null
	cd web && DATABASE_URL=$(DEMO_DB) npx drizzle-kit push --force
	$(PY) scripts/images/demo_data.py $(DEMO_DB)
	@echo "Starting the web app on the demo data: http://localhost:3000/images"
	cd web && DATABASE_URL=$(DEMO_DB) npx next dev -p 3000

excise-api:  ## run only the excise API
	./.venv/bin/excise serve

web:  ## run only the web app
	cd web && npm run dev

test:  ## every test: Python (both tools) and the web app
	$(PY) -m pytest
	cd web && npm test

test-fast:  ## the quick ones: excise, grid screening, batch runner (~5 s)
	$(PY) -m pytest tests/excise tests/images/test_grid.py tests/images/test_batch.py tests/images/test_resource_issues.py

test-web:  ## web app unit tests and type check
	cd web && npm test && npx tsc --noEmit

lint:  ## style and common-bug checks
	./.venv/bin/ruff check src tests scripts

fmt:  ## autofix what ruff can
	./.venv/bin/ruff check --fix src tests scripts

build:  ## production build of the web app
	cd web && npm run build

screenshots:  ## refresh docs/screenshots (synthetic data only: make demo-images first)
	$(PY) scripts/capture_screenshots.py

source:  ## product images: source and verify (LIMIT=10 to cap)
	$(PY) -m imagesourcing.pipeline $(if $(LIMIT),--limit $(LIMIT),)

# Publishing writes to the live storefront, so a dry run is the default.
DRY ?= 1
upload:  ## product images: publish; dry run unless DRY= (empty) is given
	$(PY) -m imagesourcing.phase2.oms_uploader $(if $(DRY),--dry-run,) $(if $(LIMIT),--limit $(LIMIT),)

clean:  ## remove caches and build output
	find . -name __pycache__ -type d -prune -not -path "./web/node_modules/*" -exec rm -rf {} +
	rm -rf .pytest_cache .ruff_cache build dist *.egg-info src/*.egg-info web/.next
