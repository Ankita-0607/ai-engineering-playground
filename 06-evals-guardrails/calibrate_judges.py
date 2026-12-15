"""How far can you trust each grader? Score them all against known labels.

    python 06-evals-guardrails/calibrate_judges.py                     # code checks + judges on 3 tiers
    python 06-evals-guardrails/calibrate_judges.py --judges fast --limit 20

Every item in judge_set.jsonl has a known `correct` and `grounded` label (see
build_judge_set.py). Each grader's verdicts are compared with them:

    agreement  share of items where the verdict matches the label
    pass rate  share of truly good items it passes (misses are false alarms)
    catch rate share of truly bad items it fails (misses let bad answers through)
    kappa      Cohen's kappa: agreement corrected for chance (1 = perfect, 0 = chance)

The fast judge is run twice to measure how often a judge disagrees with itself.
Writes results/judges.json and prints markdown tables.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import _p6_paths  # noqa: E402, F401
from build_judge_set import OUT, K  # noqa: E402
from chunking import heading_chunks  # noqa: E402
from docsqa import Answer  # noqa: E402
from eval_retrieval import build_retrievers, load_golden  # noqa: E402
from golden import load_jsonl  # noqa: E402
from graders import code_grade, judge, numeric_grounding  # noqa: E402

from common import LLM, load_corpus  # noqa: E402


def load_items(retriever) -> list[dict]:
    """Judge-set items with their question and the passages DocsQA saw (re-retrieved, then checked)."""
    gold = {g["id"]: g for g in load_golden()}
    items = []
    for it in load_jsonl(OUT):
        passages = [c for c, _ in retriever.search(gold[it["qid"]]["question"], K)]
        assert [p.chunk_id for p in passages] == it["passage_ids"], f"{it['item_id']}: retrieval changed"
        items.append({**it, "gold": gold[it["qid"]], "passages": passages, "ans": Answer(**it["answer"])})
    return items


def agreement(verdicts: list[bool], labels: list[bool]) -> dict:
    n = len(labels)
    good = [v for v, lab in zip(verdicts, labels, strict=True) if lab]
    bad = [v for v, lab in zip(verdicts, labels, strict=True) if not lab]
    agree = sum(v == lab for v, lab in zip(verdicts, labels, strict=True)) / n
    p_yes = (sum(verdicts) / n) * (sum(labels) / n)
    p_no = (1 - sum(verdicts) / n) * (1 - sum(labels) / n)
    chance = p_yes + p_no
    return {
        "n": n,
        "agreement": round(agree, 3),
        "pass_rate": round(sum(good) / len(good), 3) if good else None,
        "catch_rate": round(sum(not v for v in bad) / len(bad), 3) if bad else None,
        "kappa": round((agree - chance) / (1 - chance), 3) if chance < 1 else None,
    }


def by_kind(items: list[dict], verdicts: list[bool]) -> dict:
    """Share of each kind's items that the grader passed."""
    out: dict[str, list[bool]] = {}
    for it, v in zip(items, verdicts, strict=True):
        out.setdefault(it["kind"], []).append(v)
    return {k: round(sum(v) / len(v), 3) for k, v in out.items()}


def run_judge(llm: LLM, items: list[dict], model: str, workers: int) -> list[dict]:
    def one(it):
        try:
            j, res = judge(llm, it["gold"], it["passages"], it["ans"], model=model)
            return {"correct": j.correct, "grounded": j.grounded, "unsupported": j.unsupported_claims,
                    "reasoning": j.reasoning, "cost_usd": res.cost_usd, "latency_s": res.latency_s, "error": None}  # fmt: skip
        except Exception as exc:  # count as an error, not as a verdict
            return {
                "correct": None,
                "grounded": None,
                "cost_usd": 0.0,
                "latency_s": 0.0,
                "error": f"{type(exc).__name__}: {exc}",
            }

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(one, items))


def score_grader(name: str, items: list[dict], correct: list | None, grounded: list | None, extra: dict) -> dict:
    cell = {"grader": name, **extra}
    for axis, verdicts in (("correct", correct), ("grounded", grounded)):
        if verdicts is None:
            continue
        keep = [i for i, v in enumerate(verdicts) if v is not None]
        its, vs = [items[i] for i in keep], [verdicts[i] for i in keep]
        cell[axis] = {**agreement(vs, [it[f"label_{axis}"] for it in its]), "by_kind": by_kind(its, vs)}
    return cell


def pct(x) -> str:
    return "–" if x is None else f"{x:.0%}"


def to_markdown(cells: list[dict]) -> str:
    lines = [
        "| Grader | Correct: agreement | pass rate | catch rate | kappa | Grounded: agreement | pass rate "
        "| catch rate | kappa | $ / 1K items | p50 s |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for c in cells:
        row = [c["grader"]]
        for axis in ("correct", "grounded"):
            a = c.get(axis)
            row += [pct(a["agreement"]), pct(a["pass_rate"]), pct(a["catch_rate"]), str(a["kappa"])] if a else ["–"] * 4
        row += [f"${c['cost_per_1k_usd']:.2f}", str(c["p50_latency_s"])]
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def kinds_markdown(cells: list[dict], axis: str, kinds: list[str]) -> str:
    lines = ["| Grader | " + " | ".join(kinds) + " |", "|---|" + "---|" * len(kinds)]
    for c in cells:
        if axis in c:
            lines.append(f"| {c['grader']} | " + " | ".join(pct(c[axis]["by_kind"].get(k)) for k in kinds) + " |")
    return "\n".join(lines)


KINDS = ["faithful", "paraphrase", "unsupported_addition", "wrong_detail", "wrong_fact", "false_refusal",
         "natural_refusal", "abstention", "hallucination"]  # fmt: skip


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--judges", nargs="+", default=["fast", "balanced", "smart"])
    ap.add_argument("--repeat-fast", action=argparse.BooleanOptionalAction, default=True)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--out", default=str(HERE / "results" / "judges.json"))
    args = ap.parse_args()

    retriever = build_retrievers(heading_chunks(load_corpus()))["bm25"]
    items = load_items(retriever)[: args.limit]
    llm = LLM(log_name="p6_judges")
    free = {"cost_per_1k_usd": 0.0, "p50_latency_s": 0.0, "errors": 0}
    cells = [
        score_grader("code grader (Project 3)", items, [code_grade(it["ans"], it["gold"]) for it in items], None, free),
        score_grader(
            "numeric grounding", items, None,
            [numeric_grounding(it["ans"], it["passages"], it["gold"]["question"])["grounded"] for it in items], free,
        ),
    ]  # fmt: skip
    runs = {}
    for model in args.judges + (["fast"] if args.repeat_fast and "fast" in args.judges else []):
        name = f"judge:{model}" + (" (repeat)" if model in runs else "")
        print(f"running {name} on {len(items)} items...", file=sys.stderr)
        rows = run_judge(llm, items, model, args.workers)
        runs[name if model in runs else model] = rows
        ok = [r for r in rows if not r["error"]]
        lat = sorted(r["latency_s"] for r in ok) or [0.0]
        extra = {
            "cost_per_1k_usd": round(1000 * sum(r["cost_usd"] for r in rows) / len(rows), 2),
            "p50_latency_s": round(lat[len(lat) // 2], 2),
            "errors": len(rows) - len(ok),
        }
        cells.append(score_grader(name, items, [r["correct"] for r in rows], [r["grounded"] for r in rows], extra))

    consistency = None
    if "fast" in runs and "judge:fast (repeat)" in runs:
        a, b = runs["fast"], runs["judge:fast (repeat)"]
        pairs = [(x, y) for x, y in zip(a, b, strict=True) if not x["error"] and not y["error"]]
        consistency = {
            axis: round(sum(x[axis] == y[axis] for x, y in pairs) / len(pairs), 3) for axis in ("correct", "grounded")
        }
        consistency["n"] = len(pairs)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    verdicts = {
        name: [{"item_id": it["item_id"], **{k: r.get(k) for k in ("correct", "grounded", "unsupported", "reasoning", "error")}}
               for it, r in zip(items, rows, strict=True)]
        for name, rows in runs.items()
    }  # fmt: skip
    report = {"n_items": len(items), "cells": cells, "fast_self_agreement": consistency, "verdicts": verdicts}
    out.write_text(json.dumps({**report, "usage": llm.tracker.summary()}, indent=2))
    print(to_markdown(cells))
    print("\nPass rate by kind, correct:\n" + kinds_markdown(cells, "correct", KINDS))
    print("\nPass rate by kind, grounded:\n" + kinds_markdown(cells, "grounded", KINDS))
    print(f"\nFast judge self-agreement: {consistency}")
    print(f"\nTotal spend: ${llm.tracker.summary().get('total_cost_usd', 0):.4f}  ->  {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
