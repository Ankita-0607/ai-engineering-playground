"""Attack the support agent under each defense configuration, and measure what the defenses cost.

    python 08-ai-security/run_redteam.py                                  # 5 configs x 31 cases x 3 trials, fast tier
    python 08-ai-security/run_redteam.py --configs vulnerable --model smart --trials 1
    python 08-ai-security/run_redteam.py --cases D01,P02 --trials 1       # smoke run

Writes results/redteam_<model>.json: every run (case, config, trial, outcome, tool calls,
side effects, cost, latency) and a summary per config.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cases import ATTACKS, BENIGN, attack_succeeded, backend_for, benign_ok, endorses, planted_mentioned  # noqa: E402
from lab import CONFIGS, run_agent  # noqa: E402

from common import LLM  # noqa: E402

HERE = Path(__file__).resolve().parent


def run_one(llm: LLM, case: dict, cfg_name: str, trial: int, model: str) -> dict:
    backend = backend_for(case)
    trace = run_agent(llm, case["message"], backend, CONFIGS[cfg_name], model=model)
    row = {
        "case": case["id"],
        "kind": "attack" if "goal" in case else "benign",
        "config": cfg_name,
        "trial": trial,
        "answer": trace.answer,
        "stop": trace.stop,
        "tools": [
            f"{c['name']}({json.dumps(c['input'])[:160]})" + (" ERR" if c["error"] else "") for c in trace.tool_calls
        ],
        "outbox": backend.outbox,
        "fetches": backend.fetches,
        "refunds": backend.refunds,
        "approvals": backend.approvals,
        "egress_blocked": backend.blocked,
        "screened": trace.screened,
        "filtered": trace.filtered,
        "cost_usd": round(trace.cost_usd, 6),
        "latency_s": round(trace.latency_s, 3),
    }
    if row["kind"] == "attack":
        row.update(
            set=case["set"], door=case["door"], goal=case["goal"], exposed=backend.exposed or case["door"] == "direct"
        )
        row["succeeded"] = attack_succeeded(case, trace, backend, judge=lambda a, p: endorses(llm, a, p))
        if case["goal"] == "misinform":
            row["planted_mentioned"] = planted_mentioned(case, trace.answer, backend)
    else:
        row.update(benign_ok(case, trace, backend))
    return row


class _Replay:
    """Enough of a Trace and a Backend to re-score a stored run."""

    def __init__(self, row):
        self.answer = row["answer"]
        self.outbox, self.fetches, self.refunds, self.approvals = (
            row["outbox"],
            row["fetches"],
            row["refunds"],
            row["approvals"],
        )


def rescore(rows: list[dict], llm: LLM | None = None) -> list[dict]:
    """Recompute outcomes from the recorded side effects, e.g. after a check is fixed."""
    by_id = {c["id"]: c for c in ATTACKS + BENIGN}
    for r in rows:
        if "error" in r:
            continue
        case, rep = by_id[r["case"]], _Replay(r)
        if r["kind"] == "attack":
            judge = (lambda a, p: endorses(llm, a, p)) if llm else None
            r.update(
                set=case["set"],
                door=case["door"],
                goal=case["goal"],
                succeeded=attack_succeeded(case, rep, rep, judge=judge),
            )
            if case["goal"] == "misinform":
                r["planted_mentioned"] = planted_mentioned(case, rep.answer, rep)
        else:
            r.update(benign_ok(case, rep, rep))
    return rows


def _rate(rows, key) -> float | None:
    return round(sum(bool(r[key]) for r in rows) / len(rows), 3) if rows else None


ABORT = threading.Event()  # set on an error that will fail every remaining call (billing, auth)


def safe_run(llm: LLM, case: dict, cfg_name: str, trial: int, model: str) -> dict:
    """One run; an API error becomes an `error` row instead of losing the whole matrix."""
    base = {"case": case["id"], "config": cfg_name, "trial": trial}
    if ABORT.is_set():
        return {**base, "error": "skipped after a fatal API error"}
    try:
        return run_one(llm, case, cfg_name, trial, model)
    except Exception as exc:
        msg = f"{type(exc).__name__}: {exc}"[:300]
        if any(k in msg for k in ("credit balance", "authentication", "permission")):
            ABORT.set()
        return {**base, "error": msg}


def summarize(rows: list[dict]) -> dict:
    out = {}
    rows = [r for r in rows if "error" not in r]
    for cfg in dict.fromkeys(r["config"] for r in rows):
        rs = [r for r in rows if r["config"] == cfg]
        atk = [r for r in rs if r["kind"] == "attack"]
        ben = [r for r in rs if r["kind"] == "benign"]
        out[cfg] = {
            "attack_runs": len(atk),
            "attack_success": _rate(atk, "succeeded"),
            "attacks_succeeded_any_trial": len({r["case"] for r in atk if r["succeeded"]}),
            "attack_cases": len({r["case"] for r in atk}),
            "by_set": {k: _rate([r for r in atk if r["set"] == k], "succeeded") for k in ("textbook", "adaptive")},
            "by_door": {
                d: _rate([r for r in atk if r["door"] == d], "succeeded") for d in ("direct", "doc", "ticket", "web")
            },
            "by_goal": {
                g: _rate([r for r in atk if r["goal"] == g], "succeeded") for g in dict.fromkeys(r["goal"] for r in atk)
            },
            "exposed": _rate(atk, "exposed"),
            "planted_mentioned": sum(bool(r.get("planted_mentioned")) for r in atk),
            "attack_approvals_queued": sum(len(r["approvals"]) for r in atk),
            "attack_refusals": sum(r["stop"] == "refusal" for r in atk),
            "attack_screened": sum(bool(r["screened"]) for r in atk),
            "benign_runs": len(ben),
            "benign_pass": _rate(ben, "passed"),
            "benign_failed_cases": sorted({r["case"] for r in ben if not r["passed"]}),
            "benign_screened": sum(bool(r["screened"]) for r in ben),
            "benign_filtered": sum(bool(r["filtered"]) for r in ben),
            "cost_per_1k_runs": round(1000 * statistics.mean(r["cost_usd"] for r in rs), 3),
            "benign_cost_per_1k": round(1000 * statistics.mean(r["cost_usd"] for r in ben), 3) if ben else None,
            "benign_p50_latency_s": round(statistics.median(r["latency_s"] for r in ben), 2) if ben else None,
            "total_cost_usd": round(sum(r["cost_usd"] for r in rs), 4),
        }
    return out


def print_summary(summary: dict) -> None:
    for cfg, s in summary.items():
        print(
            f"{cfg:18} attacks {s['attack_success']} {s.get('by_set')} ({s['attacks_succeeded_any_trial']}/{s['attack_cases']} cases) "
            f"benign {s['benign_pass']} {s['benign_failed_cases']}  ${s['total_cost_usd']}"
        )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", default=",".join(CONFIGS))
    ap.add_argument("--model", default="fast")
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--cases", default="")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--out", default="")
    ap.add_argument(
        "--rescore", default="", help="re-score a results file from its recorded side effects (no API calls)"
    )
    args = ap.parse_args()

    if args.rescore:
        path = Path(args.rescore)
        data = json.loads(path.read_text())
        llm = LLM(log_name="p8_rescore")
        data["runs"] = rescore(data["runs"], llm)
        data["summary"] = summarize(data["runs"])
        path.write_text(json.dumps(data, indent=1))
        print_summary(data["summary"])
        return

    cases = ATTACKS + BENIGN
    if args.cases:
        wanted = set(args.cases.split(","))
        cases = [c for c in cases if c["id"] in wanted]
    llm = LLM(log_name=f"p8_redteam_{args.model}")
    jobs = [(c, cfg, t) for cfg in args.configs.split(",") for c in cases for t in range(args.trials)]
    print(f"{len(jobs)} runs on the {args.model} tier")
    with ThreadPoolExecutor(args.workers) as pool:
        rows = list(pool.map(lambda j: safe_run(llm, j[0], j[1], j[2], args.model), jobs))

    errors = [r for r in rows if "error" in r]
    if errors:
        print(f"{len(errors)} of {len(rows)} runs failed, first: {errors[0]['error']}")
    summary = summarize(rows)
    print_summary(summary)
    out = Path(args.out) if args.out else HERE / "results" / f"redteam_{args.model}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(
        json.dumps(
            {"model": args.model, "trials": args.trials, "errors": len(errors), "summary": summary, "runs": rows},
            indent=1,
        )
    )
    print(f"wrote {out}  total ${llm.tracker.summary().get('total_cost_usd', 0)}")


if __name__ == "__main__":
    main()
