.PHONY: install test lint fmt check p1 p2 p3 p3-retrieval p4 p5 p6 p6-judges p6-guardrails evals serve p7 p7-variants p7-cache p7-load p7-container p8 p8-redteam p8-models p8-redaction

install:
	pip install -e ".[dev,frameworks,serve]"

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

serve:
	uvicorn app:app --app-dir 07-deployment --port 8080

p7-variants:
	python 07-deployment/eval_variants.py

p7-cache:
	python 07-deployment/eval_semantic_cache.py

p7-load:
	python 07-deployment/loadtest.py

p7-container:
	python 07-deployment/measure_container.py

p7: p7-variants p7-cache p7-load

p8-redteam:
	python 08-ai-security/run_redteam.py

p8-models:
	python 08-ai-security/run_redteam.py --configs naive,vulnerable --model balanced --trials 1
	python 08-ai-security/run_redteam.py --configs naive,vulnerable --model smart --trials 1

p8-redaction:
	python 08-ai-security/eval_redaction.py

p8: p8-redteam p8-redaction
