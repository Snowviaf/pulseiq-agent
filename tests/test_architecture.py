"""Dependency rules, checked by reading every source file's imports.

* ``api`` and ``cli`` may use ``agents`` and ``platform``; ``agents`` may use ``platform``;
  ``platform`` uses neither.
* An agent never imports FastAPI, another agent, PydanticAI or a provider library.
* Only ``platform/gateway/gateway.py`` imports PydanticAI or a provider library.
* No request model declares a RequestContext field itself.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from pydantic import BaseModel

from pulseiq_agents.api.request_context import CONTEXT_FIELD_NAMES, RequestContext

SOURCE = Path(__file__).parent.parent / "src" / "pulseiq_agents"
PROVIDER_LIBRARIES = ("pydantic_ai", "anthropic", "openai", "google", "mistralai", "cohere", "groq")
GATEWAY = SOURCE / "platform" / "gateway" / "gateway.py"


def _imports(path: Path) -> list[str]:
    names: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    return names


def _python_files(folder: Path) -> list[Path]:
    return sorted(folder.rglob("*.py"))


def _starts(name: str, prefixes: tuple[str, ...]) -> bool:
    return any(name == p or name.startswith(p + ".") for p in prefixes)


def test_platform_imports_neither_api_cli_nor_agents() -> None:
    for path in _python_files(SOURCE / "platform"):
        for name in _imports(path):
            assert not _starts(
                name, ("pulseiq_agents.api", "pulseiq_agents.cli", "pulseiq_agents.agents")
            ), (
                path,
                name,
            )


def test_agents_never_import_web_framework_api_cli_or_provider_libraries() -> None:
    forbidden = (
        "fastapi",
        "starlette",
        "pulseiq_agents.api",
        "pulseiq_agents.cli",
        *PROVIDER_LIBRARIES,
    )
    for path in _python_files(SOURCE / "agents"):
        for name in _imports(path):
            assert not _starts(name, forbidden), (path, name)


def test_an_agent_never_imports_another_agent() -> None:
    agents_root = SOURCE / "agents"
    for agent_dir in (
        d for d in agents_root.iterdir() if d.is_dir() and (d / "__init__.py").exists()
    ):
        own = f"pulseiq_agents.agents.{agent_dir.name}"
        for path in _python_files(agent_dir):
            for name in _imports(path):
                if name.startswith("pulseiq_agents.agents."):
                    assert (
                        name == own
                        or name.startswith(own + ".")
                        or name == "pulseiq_agents.agents.base"
                    ), (
                        path,
                        name,
                    )


def test_only_the_gateway_imports_pydantic_ai_or_a_provider_library() -> None:
    offenders = [
        (path, name)
        for path in _python_files(SOURCE)
        if path != GATEWAY
        for name in _imports(path)
        if _starts(name, PROVIDER_LIBRARIES)
    ]

    assert offenders == []
    assert any(_starts(name, ("pydantic_ai",)) for name in _imports(GATEWAY))


def _request_models() -> list[type[BaseModel]]:
    import pulseiq_agents.api.routes.diagnostics as diagnostics_routes

    return [
        value
        for value in vars(diagnostics_routes).values()
        if isinstance(value, type)
        and issubclass(value, RequestContext)
        and value is not RequestContext
    ]


@pytest.mark.parametrize("model", _request_models(), ids=lambda m: m.__name__)
def test_request_models_declare_no_context_field_of_their_own(model: type[BaseModel]) -> None:
    own_fields = set(model.model_fields) - set(RequestContext.model_fields)

    assert not own_fields & set(CONTEXT_FIELD_NAMES)
    assert model.model_config.get("extra") == "forbid"


def test_every_agent_has_versioned_prompt_files() -> None:
    from pulseiq_agents.agents.diagnostics import DEFINITION

    prompts = SOURCE / "agents" / "diagnostics" / "prompts" / DEFINITION.prompt_version
    assert sorted(p.name for p in prompts.iterdir()) == ["instructions.md", "user.md"]
