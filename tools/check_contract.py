"""Check the contract: Nova Spectral lint, proof that the rules fire, comparison with the code.

    uv run python tools/check_contract.py [--novadhruv-openapi PATH]

1. Copies ``contract/openapi-pulseiq-agents.yaml`` into a scratch folder beside a copy of the
   novadhruv ``openapi/_shared`` folder and ``openapi/.spectral.yaml``, exactly where it will be
   published, and runs ``npx @stoplight/spectral-cli lint --ruleset .spectral.yaml`` (the command
   in novadhruv ``openapi/README.md``).
2. Relapse test, as that README asks: injects one violation per rule family into a copy and
   checks Spectral reports it, so a clean run is not taken on trust.
3. Compares the contract with the spec FastAPI generates (``tests/contract_summary.py``).

Exit code 0 only when all three pass. Needs Node (npx) and network access for the first npx run.
"""

from __future__ import annotations

import argparse
import copy
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

REPOSITORY = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPOSITORY))

import yaml  # noqa: E402 - after the path insert, on purpose
from tests.contract_summary import (  # noqa: E402
    NOT_BUILT_YET,
    differences,
    load_yaml,
    summarise,
    without_not_built_yet,
)

CONTRACT = REPOSITORY / "contract" / "openapi-pulseiq-agents.yaml"
DEFAULT_NOVADHRUV_OPENAPI = REPOSITORY.parent / "Nova" / "dotnet" / "novadhruv" / "openapi"
SPEC_NAME = "openapi-pulseiq-agents.yaml"
MODEL_CHECK = "/api/v1/diagnostics/model-check"

# One injected violation per rule family, and the rule that must report it.
RELAPSES: list[tuple[str, str]] = [
    ("nova-no-get-on-versioned-paths", "a GET on an /api/v1 path"),
    ("nova-no-query-parameters", "a query parameter"),
    ("nova-no-inline-context-fields", "tenant_id declared in a Request schema"),
    ("nova-request-body-composes-context", "a request body without allOf"),
    ("nova-errors-are-problem-json", "an error response as application/json"),
    ("nova-write-documents-400", "a POST without a 400 response"),
    ("nova-correlation-id-documented", "a 200 without the correlation header"),
    ("nova-operation-id-camel-case", "a snake_case operationId"),
]


def _inject(rule: str, document: dict[str, Any]) -> None:
    operation = document["paths"][MODEL_CHECK]["post"]
    if rule == "nova-no-get-on-versioned-paths":
        document["paths"][MODEL_CHECK]["get"] = copy.deepcopy(document["paths"]["/health"]["get"])
        document["paths"][MODEL_CHECK]["get"]["operationId"] = "pulseiqAgentsModelCheckGet"
    elif rule == "nova-no-query-parameters":
        operation["parameters"] = [{"name": "page", "in": "query", "schema": {"type": "integer"}}]
    elif rule == "nova-no-inline-context-fields":
        document["components"]["schemas"]["ModelCheckRequest"]["properties"] = {
            "tenant_id": {"type": "string"}
        }
    elif rule == "nova-request-body-composes-context":
        operation["requestBody"]["content"]["application/json"]["schema"] = {"type": "object"}
    elif rule == "nova-errors-are-problem-json":
        operation["responses"]["418"] = {
            "description": "x",
            "content": {"application/json": {"schema": {"type": "object"}}},
        }
    elif rule == "nova-write-documents-400":
        del operation["responses"]["400"]
    elif rule == "nova-correlation-id-documented":
        del operation["responses"]["200"]["headers"]
    elif rule == "nova-operation-id-camel-case":
        operation["operationId"] = "pulseiq_agents_model_check"


def _spectral(folder: Path, spec: Path) -> tuple[int, list[dict[str, Any]]]:
    npx = shutil.which("npx") or shutil.which("npx.cmd")
    if npx is None:
        raise SystemExit("npx not found: install Node to lint the contract")
    completed = subprocess.run(  # noqa: S603 - fixed arguments, no shell
        [
            npx,
            "--yes",
            "@stoplight/spectral-cli",
            "lint",
            "--ruleset",
            ".spectral.yaml",
            "--format",
            "json",
            spec.name,
        ],
        cwd=folder,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    output = completed.stdout.strip()
    start = output.find("[")
    results = json.JSONDecoder().raw_decode(output, start)[0] if start >= 0 else []
    if start < 0 and completed.returncode not in (0, 1):
        print(completed.stdout, completed.stderr, sep="\n", file=sys.stderr)
        raise SystemExit(f"Spectral did not run (exit {completed.returncode})")
    return completed.returncode, results


def _scratch(novadhruv_openapi: Path) -> Path:
    folder = Path(tempfile.mkdtemp(prefix="pulseiq-contract-"))
    shutil.copytree(novadhruv_openapi / "_shared", folder / "_shared")
    shutil.copy2(novadhruv_openapi / ".spectral.yaml", folder / ".spectral.yaml")
    return folder


def lint(novadhruv_openapi: Path) -> bool:
    folder = _scratch(novadhruv_openapi)
    spec = folder / SPEC_NAME
    shutil.copy2(CONTRACT, spec)
    _, results = _spectral(folder, spec)
    own = [r for r in results if Path(r.get("source", "")).name == SPEC_NAME]
    print(f"Spectral: {len(own)} finding(s) in {SPEC_NAME} ({len(results)} in all files read)")
    for result in own:
        line = result.get("range", {}).get("start", {}).get("line", 0) + 1
        print(
            f"  {result['code']} (severity {result['severity']}) line {line}: {result['message']}"
        )
    return not own


def relapse(novadhruv_openapi: Path) -> bool:
    folder = _scratch(novadhruv_openapi)
    original = load_yaml(CONTRACT)
    all_fired = True
    for rule, description in RELAPSES:
        document = copy.deepcopy(original)
        _inject(rule, document)
        spec = folder / SPEC_NAME
        spec.write_text(
            yaml.safe_dump(document, sort_keys=False, allow_unicode=True), encoding="utf-8"
        )
        _, results = _spectral(folder, spec)
        fired = any(
            r["code"] == rule and Path(r.get("source", "")).name == SPEC_NAME for r in results
        )
        print(f"  relapse {rule:40s} {'fires' if fired else 'DID NOT FIRE'} on {description}")
        all_fired &= fired
    return all_fired


def compare(novadhruv_openapi: Path) -> bool:
    from tests.conftest import settings_document, write_settings
    from tests.support import make_services

    from pulseiq_agents.api.app import create_app
    from pulseiq_agents.platform.config import load_settings

    settings = load_settings(write_settings(Path(tempfile.mkdtemp()), settings_document()), {})
    generated = create_app(make_services(settings)).openapi()
    shared = load_yaml(novadhruv_openapi / "_shared" / "nova-common.yaml")
    actual = summarise(generated, None)
    contract, problems = without_not_built_yet(summarise(load_yaml(CONTRACT), shared), actual)
    found = problems + differences(contract, actual)
    print(f"Generated spec vs contract: {len(found)} difference(s)")
    for line in found:
        print(f"  {line}")
    if NOT_BUILT_YET:
        print(f"  NOT COMPARED, routes not built yet ({len(NOT_BUILT_YET)}):")
        for key in sorted(NOT_BUILT_YET):
            print(f"    {key}")
    return not found


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--novadhruv-openapi", type=Path, default=DEFAULT_NOVADHRUV_OPENAPI)
    arguments = parser.parse_args()
    folder: Path = arguments.novadhruv_openapi
    if not (folder / ".spectral.yaml").exists():
        print(f"novadhruv openapi folder not found: {folder}", file=sys.stderr)
        return 2
    lint_ok = lint(folder)
    print("Relapse test (each rule must fire on an injected violation):")
    relapse_ok = relapse(folder)
    compare_ok = compare(folder)
    passed = lint_ok and relapse_ok and compare_ok
    verdict = "CONTRACT CHECK PASSED" if passed else "CONTRACT CHECK FAILED"
    if passed and NOT_BUILT_YET:
        verdict += f" (except {len(NOT_BUILT_YET)} operations not built yet)"
    print(verdict)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
