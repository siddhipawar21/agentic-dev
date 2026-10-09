from fastapi import APIRouter, Request

from app.auth.access import owned_run
from app.memory.episodic import episodic_memory
from app.models.schemas import EvaluationOut

router = APIRouter(tags=["evaluation"])


@router.get("/api/evaluation/{run_id}", response_model=list[EvaluationOut])
def get_evaluation(request: Request, run_id: str) -> list[EvaluationOut]:
    owned_run(request, run_id)
    rows = episodic_memory.evaluations_for_run(run_id)
    return [
        EvaluationOut(
            id=r.id,
            run_id=r.run_id,
            iteration=r.iteration,
            status=r.status,
            score=r.score,
            criteria=r.criteria or [],
            failures=r.failures or [],
            feedback=r.feedback or [],
            demo_simulated=r.demo_simulated,
            created_at=r.created_at,
        )
        for r in rows
    ]
