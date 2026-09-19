"""Context-grounded assistant. Does not invent project events."""

from __future__ import annotations

from fastapi import APIRouter

from app.agents.llm import get_llm
from app.config import get_settings
from app.memory.service import memory_service
from app.models.db import AgentOutput, EvaluationResult, get_db
from app.models.schemas import AssistantRequest, AssistantResponse
from app.services.workflow import get_run, list_runs, run_events, run_outputs, stats
from sqlalchemy import select

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


@router.post("/chat", response_model=AssistantResponse)
def chat(body: AssistantRequest) -> AssistantResponse:
    settings = get_settings()
    sources: list[str] = []
    facts: list[str] = []

    if body.run_id:
        run = get_run(body.run_id)
        if run:
            sources.append(f"run:{run.id}")
            facts.append(
                f"Run {run.id} status={run.status} demo_mode={run.demo_mode} iterations={run.iteration_count}/{run.max_iterations} error={run.error_message or 'none'}"
            )
            db = get_db()
            try:
                evals = list(db.scalars(select(EvaluationResult).where(EvaluationResult.run_id == run.id)))
                for ev in evals:
                    facts.append(
                        f"Evaluation iteration {ev.iteration}: status={ev.status} score={'not measured' if ev.score is None else ev.score} failures={ev.failures}"
                    )
                outputs = list(db.scalars(select(AgentOutput).where(AgentOutput.run_id == run.id)))
                for o in outputs:
                    if o.agent == "reviewer":
                        facts.append(f"Reviewer: {o.output}")
                    if o.agent == "tester":
                        facts.append(
                            f"Tester executed={o.output.get('executed')} status={o.output.get('status')} log_excerpt={(o.output.get('log') or '')[:500]}"
                        )
                    if o.agent == "planner":
                        facts.append(f"Planner goal={o.output.get('project_goal')} tasks={o.output.get('tasks')}")
            finally:
                db.close()
            for e in run_events(run.id, limit=40):
                facts.append(f"Event {e.event} agent={e.agent} status={e.status}")
        else:
            facts.append("The requested run_id was not found. Do not invent a run.")
    else:
        runs = list_runs()[:5]
        if not runs:
            facts.append("No workflow runs exist yet.")
        else:
            latest = runs[0]
            sources.append(f"run:{latest.id}")
            facts.append(f"Latest run {latest.id} status={latest.status} demo={latest.demo_mode}")
            for o in run_outputs(latest.id):
                if o.agent in {"reviewer", "tester", "planner"}:
                    facts.append(f"{o.agent}: {str(o.output)[:600]}")

    if body.project_id:
        mem = memory_service.search_semantic_memory(body.message, project_id=body.project_id, n_results=5)
        for item in mem:
            facts.append(f"Memory({item.get('memory_type') if False else item['metadata'].get('memory_type')}): {item['content'][:400]}")
            sources.append(f"memory:{item['id']}")

    facts.append(f"Platform stats: {stats()}")
    facts.append("If facts are missing, say you do not have that information. Never invent events or scores.")

    llm = get_llm()
    system = (
        "You are the platform assistant for a multi-agent software development system. "
        "Answer ONLY using the provided facts. If unknown, say so. "
        "Distinguish DEMO MODE from real LLM runs. Never present simulated metrics as experiments."
    )
    user = f"User question: {body.message}\n\nKnown facts:\n" + "\n".join(facts[:40])
    raw, _usage = llm.complete(system, user)
    if llm.name == "demo":
        reply = _demo_reply(body.message, facts)
    else:
        reply = raw
    return AssistantResponse(reply=reply, sources=sources, demo_mode=settings.effective_demo_mode)


def _demo_reply(message: str, facts: list[str]) -> str:
    lower = message.lower()
    relevant = [f for f in facts if any(k in f.lower() for k in ("fail", "review", "test", "status", "evaluation", "planner", "error"))]
    header = "DEMO MODE assistant — answers are grounded in stored workflow data only.\n\n"
    if "fail" in lower or "why" in lower:
        chunk = "\n".join(relevant[:8]) or "No failure records are stored yet."
        return header + chunk
    if "review" in lower:
        chunk = "\n".join([f for f in facts if "review" in f.lower()][:6]) or "No reviewer output is stored yet."
        return header + chunk
    if "test" in lower:
        chunk = "\n".join([f for f in facts if "tester" in f.lower() or "test" in f.lower()][:6]) or "No tester output is stored yet."
        return header + chunk
    if "planner" in lower:
        chunk = "\n".join([f for f in facts if "planner" in f.lower()][:6]) or "The Planner has not recorded output yet."
        return header + chunk
    return header + "\n".join(facts[:10])
