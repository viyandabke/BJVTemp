"""Agent provider adapters (core/agents workstream)."""

from engine.agents.claude_code import ClaudeCodeProvider
from engine.agents.fake import FakeAgentProvider, FakeScript
from engine.agents.prompt import build_prompt

__all__ = ["ClaudeCodeProvider", "FakeAgentProvider", "FakeScript", "build_prompt"]
