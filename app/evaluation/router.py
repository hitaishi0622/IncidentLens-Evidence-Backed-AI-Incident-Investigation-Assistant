from fastapi import APIRouter

from evaluation.evaluator import evaluate, load_scenarios

router = APIRouter(prefix="/api/v1/evaluation", tags=["evaluation"])


@router.get("/report")
def evaluation_report() -> dict[str, object]:
    return evaluate(load_scenarios())
