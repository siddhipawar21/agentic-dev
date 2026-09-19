from fastapi import APIRouter, HTTPException

from app.memory.episodic import episodic_memory
from app.models.schemas import EvaluationOut
from app.services.workflow import get_run

router = APIRouter(tags=["evaluation"])


@router.get("/api/evaluation/{run_id}", response_model=list[EvaluationOut])
def get_evaluation(run_id: str) -> list[EvaluationOut]:
    if not get_run(run_id):
        raise HTTPException(404, "Run not found")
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
