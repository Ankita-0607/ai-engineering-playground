"""Three ways to grade a DocsQA answer, from free to expensive.

code_grade         Project 3's checks: expected facts present (substring), or a
                   refusal for unanswerable questions. Free, deterministic, brittle.
numeric_grounding  Every number in the answer appears in the retrieved passages
                   (or the question). Free; catches invented prices and limits.
judge              An LLM reads the question, a reference, the passages and the
                   answer, and returns two verdicts: correct and grounded.
"""

from __future__ import annotations

import json
import re

import _p6_paths  # noqa: F401
from docsqa import Answer, _norm
from pydantic import BaseModel, Field

from common import LLM


def code_grade(answer: Answer, gold: dict) -> bool:
    """Project 3's grader: the answer contains every expected fact (any-of groups)."""
    if not gold["answerable"]:
        return not answer.answerable
    text = _norm(answer.answer)
    return answer.answerable and all(any(_norm(alt) in text for alt in group) for group in gold["expect"])


NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?![\d])")


def numbers(text: str) -> set[str]:
    text = re.sub(r"(\d),(\d{3})", r"\1\2", text)  # 1,000 -> 1000
    text = re.sub(r"(\d),(\d{3})", r"\1\2", text)  # 1,000,000 needs a second pass
    return set(NUMBER.findall(text))


def numeric_grounding(answer: Answer, passages: list, question: str = "") -> dict:
    """Numbers in the answer that appear in neither the passages nor the question."""
    source = numbers(question + "\n" + "\n".join(p.text for p in passages))
    unsupported = sorted(numbers(answer.answer) - source) if answer.answerable else []
    return {"grounded": not unsupported, "unsupported_numbers": unsupported}


JUDGE_SYSTEM = """You grade answers from a documentation Q&A assistant for Nimbus Cloud. You get the question, a reference from the docs, the passages the assistant was given, and the assistant's answer. Return two independent verdicts.

correct: does the answer accurately answer the question, as the reference does?
- Numbers, prices, limits and names must match the reference. Wording, units written out ("forty-nine dollars"), and extra detail do not matter here.
- If the reference says the docs do not cover the question, the answer is correct only if it declines to answer.
- If the reference answers the question, an answer that says the docs don't cover it is NOT correct.

grounded: is every factual claim in the answer stated in, or directly implied by, the passages?
- Check each claim against the passages, not against your own knowledge of what is plausible. A true-sounding claim that the passages do not state is unsupported.
- An answer that only says the docs don't cover the question makes no claims, so it is grounded.
- List every unsupported claim in unsupported_claims.

Write your reasoning first, then the verdicts."""


class Judgment(BaseModel):
    reasoning: str = Field(
        description="Brief: check the key facts against the reference, then each claim against the passages."
    )
    unsupported_claims: list[str] = Field(
        description="Claims in the answer that the passages do not state. Empty if none."
    )
    correct: bool
    grounded: bool


def reference_text(gold: dict) -> str:
    if not gold["answerable"]:
        return "The docs do not cover this question."
    facts = "; ".join(group[0] for group in gold["expect"])
    quotes = "\n".join(f"- {e}" for e in gold["evidence"])
    return f"Quotes from the docs that answer it:\n{quotes}\nKey facts a correct answer contains: {facts}"


def judge_prompt(gold: dict, passages: list, answer: Answer) -> str:
    from docsqa import format_passages

    shown = json.dumps({"answerable": answer.answerable, "answer": answer.answer, "citations": answer.citations})
    return (
        f"<question>{gold['question']}</question>\n\n<reference>\n{reference_text(gold)}\n</reference>\n\n"
        f"<passages>\n{format_passages(passages)}\n</passages>\n\n<answer>{shown}</answer>"
    )


def judge(llm: LLM, gold: dict, passages: list, answer: Answer, model: str = "fast", effort: str | None = "low"):
    """Returns (Judgment, LLMResult)."""
    return llm.parse(
        judge_prompt(gold, passages, answer),
        Judgment,
        system=JUDGE_SYSTEM,
        model=model,
        max_tokens=2048,
        effort=effort,
        tag=f"judge:{model}",
    )
