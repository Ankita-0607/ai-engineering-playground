.PHONY: install test lint fmt check p1

install:
	pip install -e ".[dev]"

test:
	pytest -q

lint:
	ruff check .

fmt:
	ruff format . && ruff check --fix .

check: lint test

p1:
	python 01-prompt-engineering/run_experiments.py
