.PHONY: up down migrate sources scrape listings runs logs test test-php test-db test-python test-python-db

export SOURCE MAX_PAGES MAX_LISTINGS JOB_ID PROXY_POOL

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
	$(worker) $(cli) runs "$$SOURCE"

logs:
	$(worker) $(cli) runs "$(SOURCE)"

test: test-php test-db test-python test-python-db

test-php:
	$(worker) composer test -- --exclude-group mysql --exclude-group proxy_lab --exclude-group fault_lab

test-db: migrate
	$(worker) composer test -- --group mysql

test-python:
	$(run) --no-deps python python -m pytest -m 'not mysql and not proxy_lab and not fault_lab'

test-python-db: migrate
	$(run) -e ESTATEWATCH_TEST_MYSQL=1 python python -m pytest -m mysql

# Run these targets with local development credentials exported from an ignored env file.
.PHONY: proxy-up proxy-down proxy-health proxy-logs fault-up fault-down test-reliability test-proxy test-fault snapshots

proxy-up:
	infrastructure/reliability/create-ca
	docker compose up -d --build --wait proxy-a proxy-b proxy-c tls-origin

proxy-down:
	docker compose stop proxy-a proxy-b proxy-c tls-origin proxy-browser

proxy-health:
	@set -e; for svc in proxy-a proxy-b proxy-c; do 		id=$$(docker compose ps -aq "$$svc"); 		test -n "$$id"; 		state=$$(docker inspect --format '{{.State.Health.Status}}' "$$id"); 		echo "$$svc $$state"; test "$$state" = healthy; 	done

proxy-logs:
	@for svc in proxy-a proxy-b proxy-c proxy-browser; do 		if docker compose ps --status running --services | grep -qx "$$svc"; then 			echo "$$svc"; docker compose exec -T "$$svc" tail -n 30 /var/log/squid/access.log; 		fi; 	done

fault-up:
	docker compose up -d --wait toxiproxy

fault-down:
	docker compose stop toxiproxy

test-reliability:
	$(run) --no-deps php composer test -- --filter 'TransportTest|CrossLanguageTest|QualityTest'
	$(run) --no-deps python python -m pytest tests/unit/test_http.py tests/unit/test_reliability.py

lab_ca = -v ./var/reliability/ca.pem:/lab/ca.pem:ro
lab_proxy = -e ESTATEWATCH_PROXY_URL=http://proxy-a:3128 -e ESTATEWATCH_PROXY_ID=proxy-a
test-proxy: proxy-up
	$(run) --no-deps $(lab_ca) $(lab_proxy) php composer test -- --group proxy_lab
	$(run) --no-deps $(lab_ca) $(lab_proxy) -e ESTATEWATCH_TEST_PROXY=1 python python -m pytest -s -m proxy_lab

test-fault: proxy-up fault-up
	$(run) --no-deps php composer test -- --group fault_lab
	$(run) --no-deps -e ESTATEWATCH_TEST_FAULT=1 python python -m pytest -s -m fault_lab


snapshots:
	$(worker) $(cli) snapshots "$(SOURCE)"

.PHONY: broker-up broker-down broker-health worker-php worker-python publish queues jobs test-queue
broker-up:
	docker compose up -d --wait --wait-timeout 90 rabbitmq

broker-down:
	docker compose stop rabbitmq

broker-health:
	docker compose exec -T rabbitmq rabbitmq-diagnostics -q check_port_connectivity

worker-php:
	$(worker) $(cli) consume

worker-python:
	$(run) python python -m estatewatch consume

publish:
	$(run) --no-deps -e MAX_PAGES -e MAX_LISTINGS -e PROXY_POOL php $(cli) publish "$$SOURCE"

queues:
	docker compose exec -T rabbitmq sh -ec 'rabbitmqctl list_queues -p "$$RABBITMQ_DEFAULT_VHOST" name messages_ready messages_unacknowledged consumers'

jobs:
	$(worker) $(cli) jobs "$$SOURCE"

test-queue:
	python3 infrastructure/queue/test_queue.py

.PHONY: scheduler-up scheduler-down scheduler-status schedule-due schedule-dry-run workers-up workers-down workers-status failed-jobs inspect-job replay-job recover-stale-jobs test-scheduler test-job-recovery

scheduler-up: broker-up migrate
	docker compose up -d scheduler

scheduler-down:
	docker compose stop scheduler

scheduler-status:
	docker compose ps scheduler

schedule-due:
	$(worker) $(cli) schedule-due

schedule-dry-run:
	$(worker) $(cli) schedule-dry-run

workers-up: broker-up migrate
	docker compose up -d php-consumer python-consumer

workers-down:
	docker compose stop php-consumer python-consumer

workers-status:
	docker compose ps -a php-consumer python-consumer

failed-jobs:
	$(worker) $(cli) failed-jobs "$(SOURCE)"

inspect-job:
	$(worker) $(cli) inspect-job "$$JOB_ID"

replay-job:
	$(worker) $(cli) replay-job "$$JOB_ID" $(if $(filter 1,$(FIX_VERIFIED)),--fix-verified)

recover-stale-jobs:
	$(worker) $(cli) recover-stale-jobs

test-scheduler:
	python3 infrastructure/queue/test_queue.py scheduler

test-job-recovery:
	python3 infrastructure/queue/test_queue.py recovery

.PHONY: test-playwright-job
test-playwright-job:
	python3 infrastructure/queue/test_queue.py playwright

.PHONY: dashboard-up dashboard-down test-dashboard

dashboard-up: broker-up migrate
	docker compose up -d --build --wait dashboard

dashboard-down:
	docker compose stop dashboard

test-dashboard:
	python3 infrastructure/dashboard/test_dashboard.py
