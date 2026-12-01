"""A fake, deterministic Nimbus Cloud ops backend.

In production these functions would call the Nimbus admin API. Here they read
fixed in-memory state, so every task in the eval has one checkable answer.
The facts are consistent with the docs in data/corpus (plan limits, prices).

Fault injection (`fail_first`) makes a tool raise a transient error on its
first call, so we can measure whether the model recovers from tool errors.
"""

from __future__ import annotations

from dataclasses import dataclass, field

WORKSPACES = {
    "ws_acme": {
        "workspace_id": "ws_acme",
        "name": "Acme Analytics",
        "plan": "Pro",
        "region": "us-east",
        "members": 18,
        "member_limit": 20,
        "runs_used_this_month": 112_400,
        "included_runs": 100_000,
        "concurrent_runs_active": 25,
        "concurrent_run_limit": 25,
        "spend_cap_usd": None,
    },
    "ws_beta": {
        "workspace_id": "ws_beta",
        "name": "Beta Labs",
        "plan": "Free",
        "region": "eu-west",
        "members": 3,
        "member_limit": 3,
        "runs_used_this_month": 1_000,
        "included_runs": 1_000,
        "concurrent_runs_active": 0,
        "concurrent_run_limit": 2,
        "spend_cap_usd": None,
    },
}

RUNS = {
    "run_1001": {
        "workspace_id": "ws_acme",
        "job": "nightly-report",
        "status": "SUCCEEDED",
        "duration_s": 252,
        "started_at": "2026-11-28T02:00:04Z",
        "error": None,
    },
    "run_1002": {
        "workspace_id": "ws_acme",
        "job": "nightly-report",
        "status": "FAILED",
        "duration_s": 3,
        "started_at": "2026-11-29T02:00:03Z",
        "error": "ModuleNotFoundError: No module named 'pandas'",
        "log_tail": [
            "Starting job nightly-report",
            "Traceback (most recent call last):",
            '  File "report.py", line 1, in <module>',
            "    import pandas as pd",
            "ModuleNotFoundError: No module named 'pandas'",
        ],
    },
    "run_1003": {
        "workspace_id": "ws_acme",
        "job": "etl-sync",
        "status": "TIMED_OUT",
        "duration_s": 3600,
        "started_at": "2026-11-29T05:00:00Z",
        "error": "Run exceeded the plan's maximum duration",
    },
    "run_1004": {
        "workspace_id": "ws_acme",
        "job": "etl-sync",
        "status": "QUEUED",
        "duration_s": 0,
        "started_at": None,
        "error": None,
    },
    "run_2001": {
        "workspace_id": "ws_beta",
        "job": "hello",
        "status": "REJECTED",
        "duration_s": 0,
        "started_at": "2026-11-30T09:12:00Z",
        "error": "QUOTA_EXCEEDED",
    },
}

INVOICES = [
    {
        "invoice_id": "inv_0311",
        "workspace_id": "ws_acme",
        "date": "2026-10-01",
        "amount_usd": 49.00,
        "description": "Pro plan - October",
        "status": "paid",
    },
    {
        "invoice_id": "inv_0342",
        "workspace_id": "ws_acme",
        "date": "2026-11-01",
        "amount_usd": 49.00,
        "description": "Pro plan - November",
        "status": "paid",
    },
    {
        "invoice_id": "inv_0343",
        "workspace_id": "ws_acme",
        "date": "2026-11-01",
        "amount_usd": 49.00,
        "description": "Pro plan - November",
        "status": "paid",
    },
    {
        "invoice_id": "inv_0350",
        "workspace_id": "ws_beta",
        "date": "2026-11-01",
        "amount_usd": 0.00,
        "description": "Free plan",
        "status": "paid",
    },
]

INCIDENTS = [
    {
        "incident_id": "inc_77",
        "title": "Elevated webhook delivery latency",
        "region": "eu-west",
        "status": "investigating",
        "started_at": "2026-11-30T08:40:00Z",
    },
]


class TransientToolError(RuntimeError):
    """A retryable upstream failure (timeout, 503)."""


class NotFoundError(LookupError):
    pass


@dataclass
class OpsBackend:
    """State + operations. One instance per task, so fault injection is per task."""

    fail_first: set[str] = field(default_factory=set)
    calls: list[str] = field(default_factory=list)

    def _maybe_fail(self, op: str) -> None:
        self.calls.append(op)
        if op in self.fail_first:
            self.fail_first.discard(op)
            raise TransientToolError(f"{op}: upstream timed out after 5s (transient, safe to retry)")

    def get_account(self, workspace_id: str) -> dict:
        self._maybe_fail("get_account")
        if workspace_id not in WORKSPACES:
            raise NotFoundError(f"workspace {workspace_id!r} not found")
        return WORKSPACES[workspace_id]

    def get_run(self, run_id: str) -> dict:
        self._maybe_fail("get_run")
        if run_id not in RUNS:
            raise NotFoundError(f"run {run_id!r} not found")
        return {"run_id": run_id, **RUNS[run_id]}

    def list_runs(self, workspace_id: str, job: str | None = None, status: str | None = None) -> list[dict]:
        self._maybe_fail("list_runs")
        if workspace_id not in WORKSPACES:
            raise NotFoundError(f"workspace {workspace_id!r} not found")
        out = []
        for run_id, r in RUNS.items():
            if r["workspace_id"] != workspace_id or (job and r["job"] != job) or (status and r["status"] != status):
                continue
            out.append({"run_id": run_id, "job": r["job"], "status": r["status"], "started_at": r["started_at"]})
        return out

    def list_invoices(self, workspace_id: str) -> list[dict]:
        self._maybe_fail("list_invoices")
        if workspace_id not in WORKSPACES:
            raise NotFoundError(f"workspace {workspace_id!r} not found")
        return [i for i in INVOICES if i["workspace_id"] == workspace_id]

    def get_status(self) -> dict:
        self._maybe_fail("get_status")
        return {"overall": "degraded" if INCIDENTS else "operational", "incidents": INCIDENTS}
