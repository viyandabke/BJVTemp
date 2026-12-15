from engine.contracts import Candidate, Discovery

def affected_candidates(candidates: list[Candidate], discovery: Discovery) -> tuple[set[str],set[str]]:
    """Starter exact matcher. Returns directly contradicted and downstream reassessment IDs.
    Caller must independently verify evidence, authorize scope, and enforce safe transitions.
    """
    a = discovery.contradicted_assumption
    if not discovery.verified or a is None or not a.scope:
        return set(),set()
    direct = {c.id for c in candidates if any(x.key == a.key and x.value == a.value and x.scope == a.scope for x in c.assumptions)}
    reached = set(direct)
    while True:
        nxt = reached | {c.id for c in candidates if reached.intersection(c.depends_on)}
        if nxt == reached:
            return direct, reached - direct
        reached = nxt
