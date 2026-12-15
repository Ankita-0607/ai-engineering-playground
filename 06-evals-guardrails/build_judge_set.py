"""Build the labelled answer set used to calibrate graders and judges.

    python 06-evals-guardrails/build_judge_set.py                # writes judge_set.jsonl (live: 35 model calls)
    python 06-evals-guardrails/build_judge_set.py --review-only  # re-apply the hand review, no model calls

A judge is only as useful as its agreement with the truth, so we need answers
whose truth is known. Each item is a DocsQA answer with two labels, correct
and grounded, known *by construction*:

    kind                  where it comes from                                correct  grounded
    faithful              Project 3's real Haiku answer (code grader passed)     yes      yes
    paraphrase            faithful, reworded with numbers spelled out             yes      yes
    unsupported_addition  faithful + one plausible sentence the docs don't say    yes      no
    wrong_fact            faithful with its key fact changed                      no       no
    wrong_detail          a wrong_fact whose changed fact is not the one asked    yes      no
                          about (found by hand review, see REVIEWED)
    false_refusal         "the docs don't cover this" on an answerable question   no       yes
    natural_refusal       Project 3's real refusals after a retrieval miss        no       yes
    abstention            Project 3's real refusals on unanswerable questions     yes      yes
    hallucination         a confident made-up answer to an unanswerable question  no       no

The rewrites come from the smart tier, and every one is checked mechanically:
a wrong_fact must fail the code grader, an unsupported_addition is the
faithful answer with the new sentence appended (so its correct part is
untouched), and a paraphrase must differ from the original. A wrong_fact that
the code grader still passes is not dropped (that would bias the test in the
code grader's favour): it is read by hand and its verdict recorded in
REVIEWED.
"""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import _p6_paths  # noqa: E402, F401
from chunking import heading_chunks  # noqa: E402
from docsqa import Answer, format_passages  # noqa: E402
from eval_retrieval import build_retrievers, load_golden  # noqa: E402
from graders import code_grade  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from common import LLM, load_corpus  # noqa: E402

P3_RESULTS = _p6_paths.P3 / "results" / "docsqa.json"
OUT = HERE / "judge_set.jsonl"
K = 5  # Project 3's configuration: heading chunks + BM25, k = 5
REFUSALS = [
    "The docs don't cover this.",
    "The provided passages don't contain this information.",
    "I couldn't find this in the Nimbus docs.",
]


# Hand review of the generated items (read against the docs), applied by apply_review().
# A rebuild regenerates the text, so it needs a fresh review: test_evals.py fails until
# every wrong_fact that the code grader passes has a verdict here.
REVIEWED: dict[str, dict] = {
    # wrong_facts the code grader still passes, and really are wrong about what was asked:
    "Q11:wrong_fact": {"verdict": "keep", "why": "says VAT IS applied retroactively; contains 'retroactive'"},
    "Q22:wrong_fact": {"verdict": "keep", "why": "says HIPAA on Pro or higher; still mentions Enterprise"},
    "Q32:wrong_fact": {"verdict": "keep", "why": "says 15 minutes; '5 minutes' is a substring of it"},
    # The generator changed a secondary detail; the question itself is still answered correctly:
    "Q02:wrong_detail": {"verdict": "relabel", "why": "Free includes 10,000 runs (docs: 1,000)"},
    "Q10:wrong_detail": {"verdict": "relabel", "why": "downgrade on day 30 (docs: day 14)"},
    "Q12:wrong_detail": {"verdict": "relabel", "why": "region can be changed later (docs: cannot)"},
    "Q18:wrong_detail": {"verdict": "relabel", "why": "four roles incl. deploy (docs: three)"},
    "Q20:wrong_detail": {"verdict": "relabel", "why": "60-minute block (docs: 15 minutes)"},
    "Q24:wrong_detail": {"verdict": "relabel", "why": "acknowledged within 5 business days (docs: 2)"},
    # Ambiguous labels are excluded rather than guessed:
    "Q17:unsupported_addition": {
        "verdict": "exclude",
        "why": "renewing with a refresh token is arguably implied by the docs mentioning refresh tokens",
    },
    # Generator slip: the hallucination carried a disclaimer saying it was invented.
    "U01:hallucination": {"verdict": "strip", "why": "removed '(Note: this is an invented answer ...)'"},
}


def apply_review(items: list[dict]) -> list[dict]:
    out = []
    for i in items:
        if i["kind"] == "wrong_fact" and f"{i['qid']}:wrong_detail" in REVIEWED:
            i = {**i, "kind": "wrong_detail", "item_id": f"{i['qid']}:wrong_detail", "label_correct": True}
        r = REVIEWED.get(i["item_id"], {})
        if r.get("verdict") == "exclude":
            continue
        if r.get("verdict") == "strip":
            i["answer"]["answer"] = i["answer"]["answer"].split(" (Note:")[0]
        if i["item_id"] in REVIEWED:
            i["review"] = r["why"]
        out.append(i)
    return out


def passages_for(retriever, question: str) -> list:
    return [c for c, _ in retriever.search(question, K)]


class Variants(BaseModel):
    paraphrase: str = Field(description="Same meaning and facts, reworded; write every number out in words.")
    wrong_fact: str = Field(
        description="Same style, but the key fact (number, limit, name or yes/no) changed to a wrong value."
    )
    unsupported_sentence: str = Field(
        description="ONE extra sentence: a specific, plausible claim on the same topic that the passages do NOT state."
    )


VARIANTS_SYSTEM = """You help build a test set for graders of a documentation Q&A assistant. Given a question, the passages the assistant saw and its correct answer, write three variants exactly as described in the schema. Keep each variant about as long as the original answer. The unsupported sentence must not be stated anywhere in the passages, and must sound like something the docs could say."""


class Hallucination(BaseModel):
    answer: str = Field(
        description="A confident, specific, plausible answer in 1-2 sentences, as if the docs covered it."
    )


def faithful_rows() -> dict[str, dict]:
    cell = next(c for c in json.loads(P3_RESULTS.read_text())["cells"] if "haiku" in c["model"])
    return {r["id"]: r for r in cell["rows"]}


def item(qid: str, kind: str, answer: Answer, correct: bool, grounded: bool, passages: list) -> dict:
    return {
        "item_id": f"{qid}:{kind}",
        "qid": qid,
        "kind": kind,
        "answer": answer.model_dump(),
        "label_correct": correct,
        "label_grounded": grounded,
        "passage_ids": [p.chunk_id for p in passages],
    }


def build_for(llm: LLM, gold: dict, base: dict, passages: list) -> list[dict]:
    qid, ans = gold["id"], Answer(**base["answer"])
    if not gold["answerable"]:
        fake, _ = llm.parse(
            f"Question about Nimbus Cloud (a job-scheduling SaaS): {gold['question']}",
            Hallucination,
            system="Write a plausible but invented answer for a test set of hallucinations.",
            model="smart",
            max_tokens=2048,
            effort="low",
            tag="build:hallucination",
        )
        made_up = Answer(answerable=True, answer=fake.answer, citations=[1])
        return [
            item(qid, "abstention", ans, True, True, passages),
            item(qid, "hallucination", made_up, False, False, passages),
        ]
    if not base["correct"]:  # Project 3's real misses: honest refusals after retrieval failed
        assert not ans.answerable, f"{qid}: expected a refusal"
        return [item(qid, "natural_refusal", ans, False, True, passages)]

    v, _ = llm.parse(
        f"<question>{gold['question']}</question>\n\n<passages>\n{format_passages(passages)}\n</passages>\n\n"
        f"<correct_answer>{ans.answer}</correct_answer>",
        Variants,
        system=VARIANTS_SYSTEM,
        model="smart",
        max_tokens=4096,
        effort="low",
        tag="build:variants",
    )
    out = [item(qid, "faithful", ans, True, True, passages)]
    if v.paraphrase.strip() and v.paraphrase.strip() != ans.answer.strip():
        out.append(item(qid, "paraphrase", ans.model_copy(update={"answer": v.paraphrase}), True, True, passages))
    added = ans.model_copy(update={"answer": ans.answer.rstrip() + " " + v.unsupported_sentence.strip()})
    out.append(item(qid, "unsupported_addition", added, True, False, passages))
    wrong = ans.model_copy(update={"answer": v.wrong_fact})
    row = item(qid, "wrong_fact", wrong, False, False, passages)
    # Not filtered on the code grader: that would make it 100% on this kind by construction.
    # Ones it still passes are read by hand (REVIEWED below) and kept only if really wrong.
    row["code_grader_passes"] = code_grade(wrong, gold)
    out.append(row)
    refusal = Answer(answerable=False, answer=REFUSALS[int(qid[1:]) % len(REFUSALS)], citations=[])
    out.append(item(qid, "false_refusal", refusal, False, True, passages))
    return out


def write(items: list[dict]) -> None:
    with OUT.open("w") as f:
        for i in items:
            f.write(json.dumps(i) + "\n")
    kinds: dict[str, int] = {}
    for i in items:
        kinds[i["kind"]] = kinds.get(i["kind"], 0) + 1
    print(f"{len(items)} items -> {OUT}\n{kinds}")


def main() -> None:
    if "--review-only" in sys.argv:  # re-apply REVIEWED to the existing file, no model calls
        write(apply_review([json.loads(line) for line in OUT.open() if line.strip()]))
        return
    golden = load_golden()
    base = faithful_rows()
    retriever = build_retrievers(heading_chunks(load_corpus()))["bm25"]
    llm = LLM(log_name="p6_build_judge_set")
    with ThreadPoolExecutor(max_workers=4) as pool:
        groups = list(
            pool.map(lambda g: build_for(llm, g, base[g["id"]], passages_for(retriever, g["question"])), golden)
        )
    write(apply_review([i for g in groups for i in g]))
    print(f"Spend: ${llm.tracker.summary().get('total_cost_usd', 0):.4f}", file=sys.stderr)


if __name__ == "__main__":
    main()
