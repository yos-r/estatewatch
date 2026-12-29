.PHONY: up down migrate sources scrape listings runs test test-php test-db

run = docker compose run --rm -T
worker = $(run) php
cli = php bin/estatewatch

up:
	docker compose build php
	docker compose up -d --wait mysql

down:
	docker compose down

migrate:
	$(worker) $(cli) migrate

sources:
	$(worker) $(cli) sources

scrape:
	$(run) -e MAX_PAGES="$(MAX_PAGES)" -e MAX_LISTINGS="$(MAX_LISTINGS)" php $(cli) scrape "$(SOURCE)"

listings:
	$(worker) $(cli) listings

runs:
	$(worker) $(cli) runs

test: test-php test-db

test-php:
	$(worker) composer test -- --exclude-group mysql

test-db: migrate
	$(worker) composer test -- --group mysql
