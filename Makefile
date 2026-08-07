PY ?= py -3.13

.PHONY: install test lint typecheck fmt fmt-check ci run dashboard fe fe-lint fe-typecheck fe-test docker docker-run docker-down clean

install:
	$(PY) -m pip install -e ".[dev]"

test:
	$(PY) -m pytest -v --tb=short

test-q:
	$(PY) -m pytest -q

lint:
	$(PY) -m ruff check src tests

typecheck:
	$(PY) -m mypy src --ignore-missing-imports

fmt:
	$(PY) -m ruff check src tests --fix
	$(PY) -m ruff format src tests

fmt-check:
	$(PY) -m ruff format --check src tests

ci: lint typecheck fmt-check test

run:
	$(PY) -m src

dashboard:
	cd frontend && npm run dev

fe:
	cd frontend && npm run lint && npx tsc --noEmit && npm test

fe-lint:
	cd frontend && npm run lint

fe-typecheck:
	cd frontend && npx tsc --noEmit

fe-test:
	cd frontend && npm test

docker:
	docker build -t forecast-price-agent:latest .
	docker build -t forecast-price-agent-frontend:latest frontend

docker-run:
	docker compose up --build

docker-down:
	docker compose down

clean:
	rm -rf data/runs/* data/checkpoints/* data/fpa.db
	rm -rf .pytest_cache .mypy_cache .ruff_cache __pycache__
	rm -rf *.egg-info build dist
