from engine.contracts import Candidate, Discovery, EvaluationResult

async def evaluate(candidate: Candidate, goal: dict) -> EvaluationResult:
    raise NotImplementedError('Evals owner: implement against actual isolated snapshot')

async def verify_constraint(discovery: Discovery) -> bool:
    raise NotImplementedError('Evals owner: verify evidence and applicability deterministically')
