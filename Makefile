.PHONY: install test lint fmt check

install:
	pip install -e ".[dev]"

test:
	pytest -q

lint:
	ruff check .

fmt:
	ruff format . && ruff check --fix .

check: lint test
