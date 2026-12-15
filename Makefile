.PHONY: install test lint fmt check p1 p2 p3 p3-retrieval p4 p5 p6 p6-judges p6-guardrails evals

install:
	pip install -e ".[dev,frameworks]"

test:
	pytest -q

lint:
	ruff check .

fmt:
	ruff format . && ruff check --fix .

check: lint test

p1:
	python 01-prompt-engineering/run_experiments.py

p2:
	python 02-tool-calling/run_concierge.py

p3-retrieval:
	python 03-rag/eval_retrieval.py

p3:
	python 03-rag/run_docsqa.py

p4:
	python 04-ai-agents/run_research.py

p5:
	python 05-agent-frameworks/run_frameworks.py

p6-judges:
	python 06-evals-guardrails/calibrate_judges.py

p6-guardrails:
	python 06-evals-guardrails/eval_guardrails.py

p6: p6-judges p6-guardrails evals

evals:
	python 06-evals-guardrails/run_evals.py
