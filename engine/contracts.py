from typing import Literal, Any
from pydantic import BaseModel, Field

class Assumption(BaseModel):
    key: str
    value: Any
    scope: dict[str, str]

class Candidate(BaseModel):
    id: str
    run_id: str
    team_id: str
    goal_version: int = 1
    parent_ids: list[str] = Field(default_factory=list)
    snapshot: str | None = None
    status: Literal['queued','running','evaluating','validated','failed','paused','pruned','canceled'] = 'queued'
    assumptions: list[Assumption] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)

class Discovery(BaseModel):
    id: str
    kind: Literal['positive','negative','complementary']
    summary: str
    evidence_refs: list[str] = Field(default_factory=list)
    scope: dict[str,str] = Field(default_factory=dict)
    contradicted_assumption: Assumption | None = None
    verified: bool = False

class EvaluationResult(BaseModel):
    passed: bool
    metrics: dict[str,float] = Field(default_factory=dict)
    discoveries: list[Discovery] = Field(default_factory=list)

class RuntimeEvent(BaseModel):
    sequence: int
    run_id: str
    type: str
    payload: dict[str,Any]
    synthetic: bool = False
