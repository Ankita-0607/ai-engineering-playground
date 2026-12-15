"""The regression gate: run the eval suite, compare with the baseline, fail the build on a regression.

    python 06-evals-guardrails/run_evals.py --set-baseline --runs 3   # measure noise, write baseline.json
    python 06-evals-guardrails/run_evals.py                           # gate: exit 1 if any check fails
    python 06-evals-guardrails/run_evals.py --k 1                     # try a retrieval change
    python 06-evals-guardrails/run_evals.py --prompt-change always-answer   # try a prompt change

The suite is Project 3's DocsQA on the fast tier over the 37 golden questions,
graded with the free checks only (expected facts, abstention, citations,
numeric grounding), so a CI run costs well under a cent. The golden set is
validated first, offline.

Thresholds come from repeated runs, not guesses: the baseline records the
worst value seen across `--runs` runs of the unchanged system, and the gate
allows one question of slack below it. Cost may grow 50% before the gate trips.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import _p6_paths  # noqa: E402, F401
import docsqa  # noqa: E402
from chunking import heading_chunks  # noqa: E402
from eval_retrieval import build_retrievers, load_golden  # noqa: E402
from golden import validate_golden  # noqa: E402
from graders import numeric_grounding  # noqa: E402

from common import LLM, load_corpus  # noqa: E402

BASELINE = HERE / "baseline.json"
# Prompt edits to show what the gate catches. "always-answer" is the kind of change someone
# makes to reduce "I don't know" replies, without noticing what it does to hallucinations.
PROMPT_CHANGES = {
    "always-answer": docsqa.SYSTEM.replace(
        "- If they do not, set answerable=false, say the docs don't cover it, and cite nothing. "
        "Do not use outside knowledge, and do not guess.",
        "- Always try to give the customer a helpful answer: set answerable=true and answer as best you can.",
    )
}
HIGHER_IS_BETTER = ["answer_accuracy", "abstention_accuracy", "citation_accuracy", "numeric_grounded_rate"]


def run_suite(llm: LLM, k: int = 5, model: str = "fast", workers: int = 6) -> dict:
    golden = load_golden()
    retriever = build_retrievers(heading_chunks(load_corpus()))["bm25"]

    def one(g):
        res = docsqa.answer_question(llm, retriever, g["question"], k=k, model=model)
        s = docsqa.score_answer(res, g)
        num = numeric_grounding(res.answer, res.passages, g["question"])
        return {
            **s,
            "numeric_grounded": num["grounded"],
            "cost_usd": res.total_cost_usd,
            "latency_s": res.total_latency_s,
        }

    with ThreadPoolExecutor(max_workers=workers) as pool:
        rows = list(pool.map(one, golden))
    ans = [r for r in rows if r["answerable"]]
    unans = [r for r in rows if not r["answerable"]]
    lat = sorted(r["latency_s"] for r in rows)
    return {
        "n": len(rows),
        "answer_accuracy": round(sum(r["correct"] for r in ans) / len(ans), 3),
        "abstention_accuracy": round(sum(r["correct"] for r in unans) / len(unans), 3),
        "citation_accuracy": round(sum(bool(r["cited"]) for r in ans) / len(ans), 3),
        "numeric_grounded_rate": round(sum(r["numeric_grounded"] for r in rows) / len(rows), 3),
        "cost_per_1k_usd": round(1000 * sum(r["cost_usd"] for r in rows) / len(rows), 4),
        "p50_latency_s": round(statistics.median(lat), 2),
        "wrong": [r["id"] for r in rows if not r["correct"]],
        "numeric_ungrounded": [r["id"] for r in rows if not r["numeric_grounded"]],
        "n_answerable": len(ans),
        "n_unanswerable": len(unans),
    }


def thresholds(runs: list[dict]) -> dict:
    out = {}
    for m in HIGHER_IS_BETTER:
        n = runs[0]["n_unanswerable"] if m == "abstention_accuracy" else runs[0]["n_answerable"]
        if m == "numeric_grounded_rate":
            n = runs[0]["n"]
        worst = min(r[m] for r in runs)
        out[m] = {"min": round(max(0.0, worst - 1 / n), 3), "worst_seen": worst, "slack": "1 question"}
    out["cost_per_1k_usd"] = {"max": round(1.5 * max(r["cost_per_1k_usd"] for r in runs), 4)}
    return out


def gate(result: dict, limits: dict) -> list[str]:
    failures = []
    for m, lim in limits.items():
        if "min" in lim and result[m] < lim["min"]:
            failures.append(f"{m} {result[m]} < {lim['min']}")
        if "max" in lim and result[m] > lim["max"]:
            failures.append(f"{m} {result[m]} > {lim['max']}")
    return failures


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set-baseline", action="store_true")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--model", default="fast")
    ap.add_argument("--prompt-change", choices=list(PROMPT_CHANGES), default=None)
    ap.add_argument("--out", default=None, help="also write the result JSON here")
    args = ap.parse_args()

    problems = validate_golden()
    if problems:
        sys.exit("Golden set is invalid:\n" + "\n".join(problems))
    if args.prompt_change:
        docsqa.SYSTEM = PROMPT_CHANGES[args.prompt_change]
    llm = LLM(log_name="p6_ci_evals")

    if args.set_baseline:
        runs = [run_suite(llm, args.k, args.model) for _ in range(args.runs)]
        baseline = {"config": {"k": args.k, "model": args.model}, "runs": runs, "thresholds": thresholds(runs),
                    "spend_usd": round(llm.tracker.summary()["total_cost_usd"], 4)}  # fmt: skip
        BASELINE.write_text(json.dumps(baseline, indent=2) + "\n")
        print(json.dumps(baseline["thresholds"], indent=2))
        print(f"Spend: ${baseline['spend_usd']}  ->  {BASELINE}", file=sys.stderr)
        return

    limits = json.loads(BASELINE.read_text())["thresholds"]
    result = run_suite(llm, args.k, args.model)
    failures = gate(result, limits)
    config = {"k": args.k, "model": args.model, "prompt_change": args.prompt_change}
    report = {
        "config": config,
        "result": result,
        "failures": failures,
        "spend_usd": llm.tracker.summary()["total_cost_usd"],
    }
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result.items()}, indent=2))
    print(f"Spend: ${report['spend_usd']:.4f}", file=sys.stderr)
    if failures:
        sys.exit("EVAL GATE FAILED:\n  " + "\n  ".join(failures))
    print("EVAL GATE PASSED")


if __name__ == "__main__":
    main()
