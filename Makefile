.PHONY: up down migrate sources scrape listings runs logs test test-php test-db test-python test-python-db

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
	$(worker) composer test -- --exclude-group mysql

test-db: migrate
	$(worker) composer test -- --group mysql

test-python:
	$(run) --no-deps python python -m pytest -m 'not mysql'

test-python-db: migrate
	$(run) -e ESTATEWATCH_TEST_MYSQL=1 python python -m pytest -m mysql
