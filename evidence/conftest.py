"""The evidence run: tests that need something from outside this repository.

    uv run pytest evidence                          every item
    uv run pytest evidence --items postgres,mariadb  only the named items

Items: ``postgres``, ``mariadb``, ``mssql`` (the database tests per dialect) and ``cipher`` (parity
with a sample made by nova-cipher). The plain ``uv run pytest`` (the unit run) never collects this
folder.

Rules (expert ruling, 4 Dec 2026): nothing skips here. A test whose setting or sample is missing
FAILS and names exactly what is missing. A skip from anywhere is turned into a failure. The summary
at the end gives each item as passed, failed (with what is missing), or held.
"""

from __future__ import annotations

from collections.abc import Generator

import pytest

from evidence.items import ITEMS, MISSING


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--items",
        default=",".join(ITEMS),
        help=f"comma-separated evidence items to run (default: all): {', '.join(ITEMS)}",
    )


def pytest_configure(config: pytest.Config) -> None:
    requested = [
        name.strip() for name in str(config.getoption("--items")).split(",") if name.strip()
    ]
    unknown = [name for name in requested if name not in ITEMS]
    if unknown:
        raise pytest.UsageError(f"unknown evidence item(s): {unknown}; known: {list(ITEMS)}")
    config.stash[_REQUESTED] = requested
    config.stash[_OUTCOMES] = {}
    config.stash[_NOTES] = {}


_REQUESTED = pytest.StashKey[list[str]]()
_OUTCOMES = pytest.StashKey[dict[str, list[tuple[str, str]]]]()
_NOTES = pytest.StashKey[dict[str, list[str]]]()


def _item_of(node: pytest.Item) -> str:
    marker = node.get_closest_marker("evidence")
    if marker is None or not marker.args:
        raise pytest.UsageError(f"{node.nodeid} has no @pytest.mark.evidence(<item>) marker")
    return str(marker.args[0])


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    requested = set(config.stash[_REQUESTED])
    kept, dropped = [], []
    for node in items:
        (kept if _item_of(node) in requested else dropped).append(node)
    if dropped:
        config.hook.pytest_deselected(items=dropped)
    items[:] = kept


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]) -> Generator[None]:
    outcome = yield
    report: pytest.TestReport = outcome.get_result()
    if report.skipped:  # nothing may skip in the evidence run
        report.outcome = "failed"
        report.longrepr = f"skips are not allowed in the evidence run: {report.longrepr}"
    if report.when == "call" or report.failed:
        text = str(report.longrepr) if report.failed else ""
        item.config.stash[_OUTCOMES].setdefault(_item_of(item), []).append((report.outcome, text))
    if report.when == "call" and report.passed:
        for key, value in report.user_properties:
            if key == "evidence_note":
                item.config.stash[_NOTES].setdefault(_item_of(item), []).append(str(value))


def pytest_terminal_summary(
    terminalreporter: pytest.TerminalReporter, config: pytest.Config
) -> None:
    outcomes = config.stash[_OUTCOMES]
    terminalreporter.section("evidence items")
    for name in ITEMS:
        if name not in config.stash[_REQUESTED]:
            terminalreporter.write_line(f"{name:9s} not requested")
            continue
        results = outcomes.get(name, [])
        if not results:
            terminalreporter.write_line(f"{name:9s} FAILED: no test ran")
            continue
        failures = [text for status, text in results if status == "failed"]
        if not failures:
            notes = "; ".join(config.stash[_NOTES].get(name, []))
            terminalreporter.write_line(
                f"{name:9s} passed ({len(results)} tests{'; ' + notes if notes else ''})"
            )
            continue
        missing = next((text for text in failures if MISSING in text), None)
        item = ITEMS[name]
        if missing is not None and item.held_reason:
            terminalreporter.write_line(
                f"{name:9s} held: {item.held_reason}; {item.needs} is not set"
            )
        elif missing is not None:
            terminalreporter.write_line(
                f"{name:9s} FAILED: missing {item.needs} ({item.how_to_provide})"
            )
        else:
            terminalreporter.write_line(
                f"{name:9s} FAILED: {len(failures)} of {len(results)} tests"
            )
