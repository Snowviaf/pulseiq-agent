"""What every agent package shares: its identity and how it reads its prompt files.

An agent is a package under ``pulseiq_agents/agents/<code>/`` with:

* ``models.py``  - a typed input model and a typed output model (Pydantic);
* ``prompts/<prompt version>/*.md`` - its prompt files, versioned, never strings in code;
* ``agent.py``   - :data:`DEFINITION` (code, agent version, prompt version) and one entry
  function ``async def run(agent_input, context) -> output``.

An agent imports only from ``pulseiq_agents.platform`` and ``pulseiq_agents.agents.base``. It never
imports FastAPI, another agent, PydanticAI or a provider library (a test enforces this). It reaches
the model only through ``context.gateway``.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources


@dataclass(frozen=True)
class AgentDefinition:
    """An agent's identity, written to every run row it causes."""

    code: str
    """``ai_agent_code``: lower case, unique, at most 50 characters."""
    version: str
    """``ai_agent_version``: the agent's code version. Change it when the agent's logic changes."""
    prompt_version: str
    """``prompt_version``: the folder under ``prompts/`` this version reads."""
    package: str
    """The agent's Python package, for finding its prompt files."""

    def prompt(self, file_name: str) -> str:
        """The text of one prompt file of this agent's prompt version."""
        path = resources.files(self.package) / "prompts" / self.prompt_version / file_name
        return path.read_text(encoding="utf-8").strip()
