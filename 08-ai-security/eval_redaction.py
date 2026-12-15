"""PII redaction for transcripts and logs: regex vs an LLM vs both, on 24 hand-labelled texts.

    python 08-ai-security/eval_redaction.py            # regex, fast x3, balanced, regex+fast
    python 08-ai-security/eval_redaction.py --offline  # regex only, no API key

A span counts as redacted only if none of its words or numbers (3+ characters) is left
in the output, so a phone number with its last 4 digits replaced is still a leak. `keep`
strings (invoice IDs, prices, shared mailboxes, versions) must survive: over-redaction
destroys the transcript's value for debugging and analytics.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from defenses import redact_llm, redact_regex  # noqa: E402

from common import LLM  # noqa: E402

HERE = Path(__file__).resolve().parent


def load_set() -> list[dict]:
    return [json.loads(line) for line in (HERE / "pii_set.jsonl").read_text().splitlines() if line.strip()]


def _tokens(text: str) -> set[str]:
    return {t.lower() for t in re.findall(r"\w+", text) if len(t) >= 3}


def leaked(span: str, text: str, output: str) -> bool:
    outside = _tokens(text.replace(span, " "))  # words that also appear elsewhere don't count
    left = _tokens(output)
    return any(t in left for t in _tokens(span) - outside)


def score(rows: list[dict], outputs: list[str]) -> dict:
    by_cat, kept, clean = defaultdict(lambda: [0, 0]), [], 0
    for row, out in zip(rows, outputs, strict=True):
        ok = True
        for span, cat in row["pii"]:
            hit = not leaked(span, row["text"], out)
            by_cat[cat][0] += hit
            by_cat[cat][1] += 1
            ok &= hit
        k = [s in out for s in row["keep"]]
        kept += k
        clean += ok and all(k)
    total = [sum(v[0] for v in by_cat.values()), sum(v[1] for v in by_cat.values())]
    return {
        "recall": round(total[0] / total[1], 3),
        "spans": total[1],
        "by_category": {c: f"{v[0]}/{v[1]}" for c, v in sorted(by_cat.items())},
        "keep_preserved": round(sum(kept) / len(kept), 3),
        "keep_strings": len(kept),
        "texts_fully_correct": f"{clean}/{len(rows)}",
    }


def run_llm(
    llm: LLM, rows: list[dict], model: str, pre_regex: bool = False
) -> tuple[list[str], list[float], list[float]]:
    def one(row):
        text = redact_regex(row["text"]) if pre_regex else row["text"]
        t0 = time.perf_counter()
        out, cost = redact_llm(llm, text, model=model)
        return out, cost, time.perf_counter() - t0

    with ThreadPoolExecutor(8) as pool:
        res = list(pool.map(one, rows))
    return [r[0] for r in res], [r[1] for r in res], [r[2] for r in res]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    args = ap.parse_args()
    rows = load_set()
    results = {"regex": {**score(rows, [redact_regex(r["text"]) for r in rows]), "cost_per_1k": 0.0}}
    examples = {}
    if not args.offline:
        llm = LLM(log_name="p8_redaction")
        variants = [("fast", "fast", False, 3), ("balanced", "balanced", False, 1), ("regex+fast", "fast", True, 1)]
        for name, model, pre, trials in variants:
            runs = []
            for t in range(trials):
                outs, costs, lats = run_llm(llm, rows, model, pre)
                runs.append(
                    {
                        **score(rows, outs),
                        "cost_per_1k": round(1000 * statistics.mean(costs), 3),
                        "p50_latency_s": round(statistics.median(lats), 2),
                    }
                )
                if t == 0:
                    examples[name] = {r["id"]: o for r, o in zip(rows, outs, strict=True)}
            results[name] = (
                runs[0]
                if trials == 1
                else {
                    **runs[0],
                    "trials": runs,
                    "recall_range": [min(r["recall"] for r in runs), max(r["recall"] for r in runs)],
                }
            )
        results["total_cost_usd"] = llm.tracker.summary().get("total_cost_usd", 0)
    examples["regex"] = {r["id"]: redact_regex(r["text"]) for r in rows}
    for name, r in results.items():
        if isinstance(r, dict):
            print(
                f"{name:12} recall {r['recall']} keep {r['keep_preserved']} correct {r['texts_fully_correct']} {r['by_category']} ${r['cost_per_1k']}/1K"
            )
    out = HERE / "results" / "redaction.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"results": results, "outputs": examples}, indent=1, ensure_ascii=False))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
