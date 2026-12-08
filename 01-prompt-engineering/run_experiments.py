"""Run the triage experiment grid and write results.

    python 01-prompt-engineering/run_experiments.py                 # full grid
    python 01-prompt-engineering/run_experiments.py --models fast --limit 10

Grid = prompt variants x model tiers, each scored on all 40 labeled tickets.
Writes results/latest.json and prints a markdown table for the README.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from prompts import VARIANTS  # noqa: E402
from triage import classify, score  # noqa: E402

from common import LLM, load_tickets, resolve_model  # noqa: E402


def run_cell(llm: LLM, tickets, variant: str, model: str, effort: str | None, workers: int) -> dict:
    with ThreadPoolExecutor(max_workers=workers) as pool:
        preds = list(pool.map(lambda t: classify(llm, t, variant, model, effort), tickets))
    metrics = score(preds, tickets)
    gold = {t.ticket_id: t for t in tickets}
    ok = [p for p in preds if p.result is not None]
    latencies = sorted(p.latency_s for p in ok) or [0.0]
    metrics.update(
        variant=variant,
        model=resolve_model(model),
        effort=effort,
        cost_per_1k_tickets_usd=round(1000 * sum(p.cost_usd for p in preds) / len(preds), 4),
        p50_latency_s=round(latencies[len(latencies) // 2], 2),
        p95_latency_s=round(latencies[max(0, int(round(0.95 * len(latencies))) - 1)], 2),
        failures=[{"ticket_id": p.ticket_id, "error": p.error} for p in preds if p.error],
        misses=[
            {"ticket_id": p.ticket_id, **p.result.model_dump()}
            for p in ok
            if any(getattr(p.result, f) != getattr(gold[p.ticket_id], f) for f in ("category", "priority", "sentiment"))
        ],
    )
    return metrics


def to_markdown(rows: list[dict]) -> str:
    head = "| Variant | Model | Category | Priority | Sentiment | All 3 exact | $ / 1K tickets | p50 s | p95 s |"
    sep = "|---|---|---|---|---|---|---|---|---|"
    lines = [head, sep]
    for r in rows:
        lines.append(
            f"| {r['variant']} | {r['model']} | {r['category_acc']:.0%} | {r['priority_acc']:.0%} | "
            f"{r['sentiment_acc']:.0%} | {r['exact_match']:.0%} | ${r['cost_per_1k_tickets_usd']:.2f} | "
            f"{r['p50_latency_s']} | {r['p95_latency_s']} |"
        )
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variants", nargs="+", default=list(VARIANTS))
    ap.add_argument("--models", nargs="+", default=["fast", "balanced", "smart"])
    ap.add_argument("--effort", default="low")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default=str(HERE / "results" / "latest.json"))
    args = ap.parse_args()

    tickets = load_tickets()[: args.limit]
    llm = LLM(log_name="p1_triage")
    rows = []
    for model in args.models:
        for variant in args.variants:
            print(f"running {variant} x {model} on {len(tickets)} tickets...", file=sys.stderr)
            row = run_cell(llm, tickets, variant, model, args.effort, args.workers)
            if row["errors"] == row["n"]:
                # Every call failed: a config problem (no API key, bad model ID), not a result.
                # Stop before writing a table of 0% rows that looks like a measurement.
                sys.exit(f"All {row['n']} calls failed for {variant} x {model}: {row['failures'][0]['error']}")
            rows.append(row)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"rows": rows, "usage": llm.tracker.summary()}, indent=2))
    print(to_markdown(rows))
    print(f"\nTotal spend: ${llm.tracker.summary().get('total_cost_usd', 0):.4f}  ->  {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
