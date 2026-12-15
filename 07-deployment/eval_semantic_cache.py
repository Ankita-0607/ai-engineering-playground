"""Semantic caching: how many paraphrases does it catch, and how many wrong answers does it serve?

    python 07-deployment/eval_semantic_cache.py --generate   # write cache_probes.jsonl (live, ~37 calls)
    python 07-deployment/eval_semantic_cache.py              # threshold sweep (offline, free)

The cache holds the 37 golden questions. Two kinds of probe are looked up:

    paraphrase   the same question reworded (2 per golden question, generated). A hit
                 on the right entry saves a model call; a hit on another entry is a
                 wrong answer.
    near_miss    looks like a golden question but needs a different answer ("Enterprise"
                 instead of "Pro", "upgrade" instead of "downgrade"). Hand-written. Any
                 hit is a wrong answer served from the cache.

Similarity is cosine over Project 3's LSA embeddings (fit on the docs). The exact
normalized-question cache is the baseline: it never serves a wrong answer.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import _p7_paths  # noqa: E402, F401
from cache import SemanticCache, normalize  # noqa: E402
from chunking import heading_chunks  # noqa: E402
from eval_retrieval import load_golden  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402
from retrieval import LSAEmbedder  # noqa: E402

from common import LLM, load_corpus  # noqa: E402

PROBES = HERE / "cache_probes.jsonl"
THRESHOLDS = [0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95, 0.99]

# (looks like, question). Each needs a different answer from the golden question it resembles.
NEAR_MISSES = [
    ("Q01", "How much does the Enterprise plan cost per month?"),
    ("Q01", "How much does the Free plan cost per month?"),
    ("Q03", "What do runs above the Free quota cost?"),
    ("Q04", "What is the longest a single run can last on Pro?"),
    ("Q05", "We need a 4th teammate on Free. What does an extra seat cost?"),
    ("Q06", "If I move to a more expensive plan, when does the change apply?"),
    ("Q08", "Can I pay with a bank transfer?"),
    ("Q12", "Which region should EU customers use for data residency?"),
    ("Q14", "How many members fit in one Pro workspace?"),
    ("Q16", "After I create a key, how long until it starts working?"),
    ("Q17", "How long is an OAuth refresh token valid?"),
    ("Q19", "How many API requests per minute can a Free key make?"),
    ("Q21", "How many runs can a Pro workspace have running at the same time?"),
    ("Q23", "After we delete a project, how long until its data is gone?"),
    ("Q25", "What uptime does Nimbus guarantee for Pro customers?"),
    ("Q26", "What credit do we get if monthly uptime falls below 99.95%?"),
    ("Q27", "How quickly does support answer Enterprise customers?"),
    ("Q29", "How much memory can a single run use?"),
    ("Q31", "If my endpoint is down, for how long can I replay a run event?"),
    ("Q33", "What is the largest incoming request body the API accepts?"),
]


class Paraphrases(BaseModel):
    light: str = Field(description="The same question with small wording changes.")
    heavy: str = Field(description="The same question asked the way a different customer would, with different words.")


def generate() -> None:
    llm = LLM(log_name="p7_cache_probes")

    def one(g):
        p, _ = llm.parse(
            f"Question: {g['question']}",
            Paraphrases,
            system="Rewrite a customer's support question two ways. Keep exactly the same meaning: same plan, "
            "same limit, same direction. Do not answer it.",
            model="balanced",
            max_tokens=1024,
            effort="low",
            tag="probes:paraphrase",
        )
        return [
            {"kind": "paraphrase", "variant": "light", "qid": g["id"], "text": p.light},
            {"kind": "paraphrase", "variant": "heavy", "qid": g["id"], "text": p.heavy},
        ]

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = [r for group in pool.map(one, load_golden()) for r in group]
    rows += [{"kind": "near_miss", "qid": qid, "text": text} for qid, text in NEAR_MISSES]
    with PROBES.open("w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    print(f"{len(rows)} probes -> {PROBES}; spend ${llm.tracker.summary()['total_cost_usd']:.4f}")


def sweep() -> dict:
    golden = load_golden()
    probes = [json.loads(line) for line in PROBES.open() if line.strip()]
    embedder = LSAEmbedder()
    embedder.fit([c.indexed_text for c in heading_chunks(load_corpus())])
    cache = SemanticCache(embedder.embed, threshold=1.0)
    for g in golden:
        cache.put("v", g["question"], {"qid": g["id"]})
    exact = {normalize(g["question"]): g["id"] for g in golden}
    nearest = []
    for p in probes:
        i, sim = cache.nearest("v", p["text"])
        nearest.append({**p, "nearest": cache.values[i]["qid"], "similarity": round(sim, 3)})

    def rates(hit_fn) -> dict:
        para = [n for n in nearest if n["kind"] == "paraphrase"]
        near = [n for n in nearest if n["kind"] == "near_miss"]
        right = sum(hit_fn(n) and n["nearest"] == n["qid"] for n in para)
        wrong_para = sum(hit_fn(n) and n["nearest"] != n["qid"] for n in para)
        wrong_near = sum(hit_fn(n) for n in near)
        return {
            "paraphrase_hit_rate": round(right / len(para), 3),
            "paraphrase_wrong_hits": wrong_para,
            "near_miss_hits": wrong_near,
            "near_miss_hit_rate": round(wrong_near / len(near), 3),
            "wrong_answers_served": wrong_para + wrong_near,
            "lookups": len(nearest),
        }

    rows = [{"cache": "exact (normalized)", **rates(lambda n: normalize(n["text"]) in exact)}]
    for t in THRESHOLDS:
        rows.append({"cache": f"semantic >= {t}", "threshold": t, **rates(lambda n, t=t: n["similarity"] >= t)})
    return {"n_paraphrases": sum(n["kind"] == "paraphrase" for n in nearest), "n_near_misses": len(NEAR_MISSES),
            "rows": rows, "nearest": nearest}  # fmt: skip


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--generate", action="store_true")
    ap.add_argument("--out", default=str(HERE / "results" / "semantic_cache.json"))
    args = ap.parse_args()
    if args.generate:
        generate()
    report = sweep()
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(report, indent=2))
    print(f"paraphrases: {report['n_paraphrases']}, near-misses: {report['n_near_misses']}\n")
    print(
        "| Cache | Paraphrases served the right answer | Paraphrases served a wrong answer | Near-misses served a wrong answer |"
    )
    print("|---|---|---|---|")
    for r in report["rows"]:
        print(f"| {r['cache']} | {r['paraphrase_hit_rate']:.0%} | {r['paraphrase_wrong_hits']} | "
              f"{r['near_miss_hits']} / {report['n_near_misses']} |")  # fmt: skip


if __name__ == "__main__":
    main()
