"""Prompt variants for the ticket-triage experiment.

Each variant changes ONE thing so the results table isolates its effect:

    naive     -> bare instruction + label names (what most first drafts look like)
    guided    -> + a system prompt with role, label definitions and tie-break rules
    few_shot  -> + hand-written worked examples (NOT taken from the eval set)

The few-shot examples are synthetic on purpose: copying eval tickets into the
prompt would leak the answers and inflate accuracy, which is the single most
common mistake in prompt-engineering write-ups.
"""

from __future__ import annotations

LABELS = {
    "category": ["billing", "technical", "account", "feature_request", "security"],
    "priority": ["low", "medium", "high", "urgent"],
    "sentiment": ["positive", "neutral", "negative"],
}

NAIVE_INSTRUCTION = """Classify this customer support ticket.

category: one of {category}
priority: one of {priority}
sentiment: one of {sentiment}

Ticket subject: {subject}
Ticket body: {body}"""

GUIDED_SYSTEM = """You are the support triage system for Nimbus Cloud, a SaaS platform that runs background jobs, scheduled tasks and webhook-driven workflows. Your labels route tickets to the right team and set response deadlines, so consistency matters more than creativity.

## Category - which team owns the customer's *ask*
- billing: charges, refunds, invoices, payment methods, plan pricing, overage costs.
- technical: jobs, runs, deploys, API errors, webhooks delivery, CLI, regions, limits behaviour.
- account: members, seats, ownership, login/2FA access, workspace deletion, plan downgrades' effect on members.
- feature_request: asks for something Nimbus does not do today, or pure feedback/praise with no question.
- security: leaked credentials, vulnerability reports, compliance (SOC 2, HIPAA, encryption), signature verification, exposed secrets.

Tie-break rules:
1. Label the customer's *request*, not the background story. "Jobs keep failing, refund me" is billing because the ask is a refund.
2. Anything involving exposed secrets, keys or vulnerabilities is security, even if it is also technical.
3. Compliance documentation requests (SOC 2 reports, BAAs) are security.

## Priority - how fast someone must act
- urgent: production is down for the customer, or there is an active security exposure (leaked key, exploitable vulnerability).
- high: a core workflow is blocked or money was charged incorrectly, but no active exposure; or the customer is locked out.
- medium: a real problem or decision with a workaround or a deadline that is not today.
- low: how-to questions, feature requests, praise.

## Sentiment - the customer's tone, not the severity
- negative: frustration, anger, complaints, demands.
- neutral: factual questions and reports, even about serious problems.
- positive: praise or thanks.

Keep the reasoning field to one short sentence."""

GUIDED_USER = """Ticket subject: {subject}
Ticket body: {body}"""

# Synthetic examples covering the tie-break rules. None of these appear in data/tickets.jsonl.
FEW_SHOT_EXAMPLES = [
    {
        "subject": "Scheduler broken, I want a refund",
        "body": "Cron jobs didn't fire for two days and we missed reports. I'm done - refund this month.",
        "category": "billing",
        "priority": "high",
        "sentiment": "negative",
        "reasoning": "The ask is a refund (rule 1); money issue blocking trust, angry tone.",
    },
    {
        "subject": "Test key in screenshot",
        "body": "A teammate posted a screenshot with an nmb_test_ key in our public Discord. Should we worry?",
        "category": "security",
        "priority": "urgent",
        "sentiment": "neutral",
        "reasoning": "Exposed credential is an active security exposure (rule 2); calm tone.",
    },
    {
        "subject": "How do cron expressions work?",
        "body": "Does Nimbus support seconds in cron schedules, or minimum one minute?",
        "category": "technical",
        "priority": "low",
        "sentiment": "neutral",
        "reasoning": "How-to question about product behaviour.",
    },
    {
        "subject": "Need ISO 27001 certificate",
        "body": "Our vendor review requires your ISO 27001 certificate by end of month.",
        "category": "security",
        "priority": "medium",
        "sentiment": "neutral",
        "reasoning": "Compliance documentation request (rule 3) with a non-immediate deadline.",
    },
    {
        "subject": "Kudos to support",
        "body": "Your support engineer fixed our webhook issue in 20 minutes. Amazing service!",
        "category": "feature_request",
        "priority": "low",
        "sentiment": "positive",
        "reasoning": "Pure praise with no question.",
    },
    {
        "subject": "Removed member still has access?",
        "body": "We removed a contractor yesterday but they say they can still see the dashboard. Please check.",
        "category": "account",
        "priority": "high",
        "sentiment": "neutral",
        "reasoning": "Member access problem; potential exposure but no leaked secret, so account/high.",
    },
]


def build_naive(subject: str, body: str) -> tuple[str | None, list[dict]]:
    text = NAIVE_INSTRUCTION.format(
        subject=subject,
        body=body,
        **{k: ", ".join(v) for k, v in LABELS.items()},
    )
    return None, [{"role": "user", "content": text}]


def build_guided(subject: str, body: str) -> tuple[str | None, list[dict]]:
    return GUIDED_SYSTEM, [{"role": "user", "content": GUIDED_USER.format(subject=subject, body=body)}]


def build_few_shot(subject: str, body: str) -> tuple[str | None, list[dict]]:
    """Few-shot as alternating user/assistant turns: the model sees worked examples
    in exactly the format it must produce."""
    import json

    messages: list[dict] = []
    for ex in FEW_SHOT_EXAMPLES:
        messages.append({"role": "user", "content": GUIDED_USER.format(subject=ex["subject"], body=ex["body"])})
        answer = {k: ex[k] for k in ("reasoning", "category", "priority", "sentiment")}
        messages.append({"role": "assistant", "content": json.dumps(answer)})
    messages.append({"role": "user", "content": GUIDED_USER.format(subject=subject, body=body)})
    return GUIDED_SYSTEM, messages


VARIANTS = {
    "naive": build_naive,
    "guided": build_guided,
    "few_shot": build_few_shot,
}
