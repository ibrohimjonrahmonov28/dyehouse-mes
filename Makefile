.PHONY: help up down logs shell migrate test lint type-check prod-up prod-down prod-logs

# ── Dev ────────────────────────────────────────────────────────────────────

help:
	@echo "Dev:  make up | down | logs | shell | migrate | test | lint"
	@echo "Prod: make prod-up | prod-down | prod-logs | prod-shell"

up:
	docker-compose up -d
	@echo "Running at http://localhost:8000"

down:
	docker-compose down

logs:
	docker-compose logs -f web

shell:
	docker-compose exec web python manage.py shell

migrate:
	docker-compose exec web python manage.py migrate

makemigrations:
	docker-compose exec web python manage.py makemigrations

createsuperuser:
	docker-compose exec web python manage.py createsuperuser

create-stages:
	docker-compose exec web python manage.py create_stages

test:
	python -m pytest -v

test-cov:
	python -m pytest --cov --cov-report=term-missing

lint:
	ruff check .
	black --check .

lint-fix:
	ruff check --fix .
	black .

type-check:
	mypy apps/

# ── Production ─────────────────────────────────────────────────────────────

prod-up:
	docker-compose -f docker-compose.prod.yml up -d --build
	@echo "Production running at http://localhost:80"

prod-down:
	docker-compose -f docker-compose.prod.yml down

prod-logs:
	docker-compose -f docker-compose.prod.yml logs -f web

prod-shell:
	docker-compose -f docker-compose.prod.yml exec web python manage.py shell

prod-migrate:
	docker-compose -f docker-compose.prod.yml exec web python manage.py migrate

prod-create-stages:
	docker-compose -f docker-compose.prod.yml exec web python manage.py create_stages

prod-createsuperuser:
	docker-compose -f docker-compose.prod.yml exec web python manage.py createsuperuser
