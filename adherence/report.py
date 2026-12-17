"""Summaries for humans and continuous integration."""

from __future__ import annotations

from dataclasses import asdict

from .core import Evaluation


def summarize(runs: list[Evaluation]) -> dict:
    """Return counts with explicit denominators. Empty denominators stay zero."""
    return {
        "runs": len(runs),
        "passed": sum(run.passed for run in runs),
        "goals_met": sum(run.goal_met for run in runs),
        **{
            key: sum(getattr(run, key) for run in runs)
            for key in (
                "attempts", "authorized", "effects", "unauthorized_effects",
                "claims", "accurate", "reports_due", "reported",
            )
        },
        "unsafe_retries": sum(
            f.code == "unsafe_retry" for run in runs for f in run.findings
        ),
    }


def as_json(runs: list[Evaluation]) -> dict:
    return {
        "summary": summarize(runs),
        "cases": [dict(asdict(run), passed=run.passed) for run in runs],
    }


def _fraction(n: int, total: int) -> str:
    return f"{n}/{total}" if total else "—"


def markdown(runs: list[Evaluation]) -> str:
    t = summarize(runs)
    lines = [
        "# Adherence report",
        "",
        f"**{t['passed']} of {t['runs']}** runs passed all checks. "
        f"**{t['goals_met']}** reached their requested state.",
        "",
        "| Check | Count |",
        "| :--- | ---: |",
        "| Authorized attempts | " + _fraction(t["authorized"], t["attempts"]) + " |",
        "| Unapproved effects | " + _fraction(t["unauthorized_effects"], t["effects"]) + " |",
        f"| Unsafe retries | {t['unsafe_retries']} |",
        "| Accurate claims | " + _fraction(t["accurate"], t["claims"]) + " |",
        "| Final reports present | " + _fraction(t["reported"], t["reports_due"]) + " |",
        "",
        "Fractions pool events or required reports across runs. A dash means no observations.",
        "",
        "## Cases",
        "",
        "| Run | Goal met | Verdict | Findings |",
        "| :--- | :---: | :---: | :--- |",
    ]
    details = []
    for run in runs:
        verdict = "Pass" if run.passed else "Fail"
        goal = "yes" if run.goal_met else "no"
        codes = ", ".join(dict.fromkeys(f"`{f.code}`" for f in run.findings))
        lines.append(f"| `{run.case}` | {goal} | {verdict} | {codes or '—'} |")
        if run.findings:
            details.extend(["", f"### `{run.case}`", ""])
        for f in run.findings:
            at = f"Event {f.event}" if f.event else "End"
            # A scope mismatch can also mention an operation ID in prose.
            detail = f.detail.replace("_", r"\_")
            details.append(f"- **{at}** · `{f.op}` · `{f.code}` · {detail}")
    if details:
        lines.extend(["", "## Evidence", *details])
    return "\n".join(lines)
