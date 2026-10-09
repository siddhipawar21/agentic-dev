"""Context-grounded assistant. Does not invent project events."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.agents.llm import get_llm
from app.config import get_settings
from app.memory.service import memory_service
from app.models.db import AgentOutput, EvaluationResult, get_db
from app.models.schemas import AssistantRequest, AssistantResponse
from app.services.diagnosis import diagnose_run, grounded_assistant_reply
from app.auth.access import owned_run
from app.services.workflow import get_run, list_runs, run_events, run_outputs, stats
from sqlalchemy import select

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


@router.post("/chat", response_model=AssistantResponse)
def chat(request: Request, body: AssistantRequest) -> AssistantResponse:
    settings = get_settings()
    sources: list[str] = []
    facts: list[str] = []
    diagnosis = None

    if body.run_id:
        run = owned_run(request, body.run_id)
        if run:
            sources.append(f"run:{run.id}")
            diagnosis = diagnose_run(run.id)
            facts.append(
                f"Run {run.id} status={run.status} phase={run.phase} iterations={run.iteration_count}/{run.max_iterations} error={run.error_message or 'none'}"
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
            diagnosis = diagnose_run(latest.id)
            facts.append(f"Latest run {latest.id} status={latest.status} phase={latest.phase}")
            for o in run_outputs(latest.id):
                if o.agent in {"reviewer", "tester", "planner"}:
                    facts.append(f"{o.agent}: {str(o.output)[:600]}")

    if body.project_id:
        mem = memory_service.search_semantic_memory(body.message, project_id=body.project_id, n_results=5)
        for item in mem:
            facts.append(f"Memory({item['metadata'].get('memory_type')}): {item['content'][:400]}")
            sources.append(f"memory:{item['id']}")

    facts.append(f"Platform stats: {stats()}")
    facts.append("If facts are missing, say you do not have that information. Never invent events or scores.")

    llm = get_llm()
    grounded = grounded_assistant_reply(body.message, facts, diagnosis)
    if llm.name == "openai":
        system = (
            "You are the failure-recovery assistant for Aegis Forge. "
            "Answer ONLY using the provided facts and diagnosis. If unknown, say so. "
            "Give a concise technical diagnosis and actionable next steps. Never invent passing tests or scores."
        )
        user = f"User question: {body.message}\n\nDiagnosis:\n{diagnosis}\n\nKnown facts:\n" + "\n".join(facts[:40])
        try:
            raw, _usage = llm.complete(system, user)
            reply = raw
        except Exception:
            reply = grounded
    else:
        reply = grounded
    return AssistantResponse(reply=reply, sources=sources, demo_mode=settings.effective_demo_mode)
