"""Retired: the runtime now uses the evals-owned evaluator.

The interim deterministic adapter was replaced by
``evals.runtime_adapter.EvalsKVEvaluator`` (same constructor, predicate registry
and outcome rule; adds a scrubbed candidate environment, checksummed evidence,
stateless verification and the reference-fix discriminating control). This
alias keeps in-flight branches that still import ``InterimKVEvaluator`` working.
"""

from evals.runtime_adapter import EvalsKVEvaluator as InterimKVEvaluator

__all__ = ["InterimKVEvaluator"]
