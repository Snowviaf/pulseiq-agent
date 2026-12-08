"""``pulseiq-agents golden-set``: run the call summary agent over the golden set and report.

    pulseiq-agents golden-set [--folder PATH] [--report PATH]

The folder is ``CallSummary:GoldenSetFolder`` unless ``--folder`` is given; it holds one JSON file
per call (form in ``agents/call_summary/golden.py``). Each call is summarised once, through the
gateway (so the daily limit applies and every model call is a run row, caller ``job``, user
``GOLDENSET``), and scored against its reference. Nothing is written to the summary table.

The report, printed and optionally written to ``--report``, holds numbers per section and counts:
no words from any call (technical notes v0.4, section 9). It runs on STUK staging only, where the
golden set is; the expert sets the pass marks after the first run. It runs on every prompt change.

Exit codes: 0 the report was made; 1 no call could be summarised (or the folder is empty or
missing); 2 the command could not start.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from pydantic import ValidationError

from pulseiq_agents.agents.call_summary import CallSummaryInput, run
from pulseiq_agents.agents.call_summary.golden import GoldenCall, GoldenReport
from pulseiq_agents.platform.config import SERVICE_NAME
from pulseiq_agents.platform.errors import DailyLimitReachedError, ModelCallError
from pulseiq_agents.platform.ids import new_correlation_id
from pulseiq_agents.platform.logs import CORRELATION_ID, error_fields
from pulseiq_agents.platform.run_context import RunContext
from pulseiq_agents.platform.services import Services

GOLDEN_SET_USER = "GOLDENSET"
"""``created_by`` on the run rows of a golden-set run, so they are told apart from real work."""

_log = logging.getLogger(__name__)


def golden_files(folder: Path) -> list[Path]:
    return sorted(path for path in folder.glob("*.json") if path.is_file())


async def run_golden_set(services: Services, folder: Path) -> GoldenReport:
    correlation_id = new_correlation_id()
    CORRELATION_ID.set(correlation_id)
    identity = services.settings.service_identity
    context = RunContext(
        tenant_id=identity.tenant_id,
        company_code=identity.company_code,
        branch_code=identity.branch_code,
        acting_user=GOLDEN_SET_USER,
        caller_code="job",
        correlation_id=correlation_id,
        origin=SERVICE_NAME,
        gateway=services.gateway,
    )
    report = GoldenReport()
    for path in golden_files(folder):
        report.files += 1
        try:
            call = GoldenCall.model_validate_json(path.read_bytes().removeprefix(b"\xef\xbb\xbf"))
        except ValidationError, OSError:
            report.unreadable_files += 1
            _log.warning("Golden-set file not readable", extra={"file_number": report.files})
            continue
        try:
            output = await run(
                CallSummaryInput(
                    transcript_text=call.text,
                    language_code=call.language_code,
                    call_date=call.call_date,
                    company_name=services.settings.call_summary.company_name,
                    short_call_word_limit=services.settings.call_summary.short_call_words,
                ),
                context,
            )
        except DailyLimitReachedError:
            report.failed.append(f"{call.transcript_id} limit")
            _log.warning("Golden-set run stopped: daily limit reached")
            break
        except ModelCallError as error:
            report.failed.append(f"{call.transcript_id} {error.failure_class}")
            continue
        except Exception as error:  # noqa: BLE001 - one call's failure must not end the run
            _log.error("Golden-set call failed", extra=error_fields(error))
            report.failed.append(f"{call.transcript_id} unexpected")
            continue
        report.add(call, output.summary)
    return report


def print_report(report: GoldenReport) -> None:
    def percent(value: float | None) -> str:
        return "   -" if value is None else f"{value * 100:3.0f}%"

    print(
        f"files {report.files}, unreadable {report.unreadable_files}, "
        f"summarised {report.summarised}, failed {len(report.failed)}"
    )
    print(f"{'section':16s} {'calls':>5s} {'agree':>6s} {'items':>5s} {'quoted':>7s}")
    for code, score in report.sections.items():
        print(
            f"{code:16s} {score.calls_scored:5d} {percent(score.agreement()):>6s} "
            f"{score.items:5d} {percent(score.verified_quote_share()):>7s}"
        )
    for failure in report.failed:
        print(f"failed: {failure}")


def write_report(report: GoldenReport, path: Path) -> None:
    path.write_text(json.dumps(report.as_dict(), indent=2) + "\n", encoding="utf-8")
