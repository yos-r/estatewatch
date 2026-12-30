.PHONY: up down migrate sources scrape listings runs logs test test-php test-db test-python test-python-db browser-up browser-health browser-down test-browser browser-python browser-benchmark browser-exercise browser-stale browser-stale-reproduce

export SOURCE MAX_PAGES MAX_LISTINGS

run = docker compose run --rm -T
worker = $(run) php
cli = php bin/estatewatch

up:
	docker compose build php python
	docker compose up -d --wait mysql

down:
	docker compose down

migrate:
	$(worker) $(cli) migrate

sources:
	$(worker) $(cli) sources

scrape:
	@service=$$($(worker) $(cli) worker-for "$$SOURCE") && \
	case "$$service" in \
		php) $(run) -e MAX_PAGES -e MAX_LISTINGS php $(cli) scrape "$$SOURCE" ;; \
		python) $(run) -e MAX_PAGES -e MAX_LISTINGS python python -m estatewatch scrape "$$SOURCE" ;; \
		*) exit 1 ;; \
	esac

listings:
	$(worker) $(cli) listings

runs:
	$(worker) $(cli) runs

logs:
	$(worker) $(cli) runs "$(SOURCE)"

test: test-php test-db test-python test-python-db

test-php:
	$(worker) composer test -- --exclude-group mysql --exclude-group browser

test-db: migrate
	$(worker) composer test -- --group mysql

test-python:
	$(run) --no-deps python python -m pytest -m 'not mysql'

test-python-db: migrate
	$(run) -e ESTATEWATCH_TEST_MYSQL=1 python python -m pytest -m mysql

browser-up:
	docker compose up -d --wait selenium playground

browser-exercise: browser-up
	$(run) --no-deps php php bin/selenium-exercise.php

browser-stale: browser-up
	$(run) --no-deps php php bin/selenium-stale.php

browser-stale-reproduce: browser-up
	$(run) --no-deps php php bin/selenium-stale.php --reproduce

browser-health:
	docker compose exec -T selenium /opt/bin/check-grid.sh

browser-down:
	docker compose stop selenium playground

test-browser: migrate
	$(run) -e BROWSER_TEST_METRICS php composer test -- --group browser

browser-python:
	$(run) --no-deps -v ./apps/python-worker/pyproject.toml:/app/apps/python-worker/pyproject.toml:ro -v ./apps/python-worker/exercises:/exercises:ro python \
		sh -ec "python -m pip install --quiet --no-cache-dir '.[browser]' && python /exercises/selenium_remote.py"

browser-benchmark:
	$(worker) php tests/benchmark_browser.php
