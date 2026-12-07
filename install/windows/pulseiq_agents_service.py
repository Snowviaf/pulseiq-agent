"""The pulseiq-agents Windows service (pywin32), and its install and remove commands.

Run from an ELEVATED prompt, in the service's folder, through ``install-service.ps1`` and
``remove-service.ps1`` beside this file (they call ``install`` and ``remove`` below).

How it runs (pywin32 312, ``win32serviceutil.py``):

* The service program is pywin32's ``pythonservice.exe``. ``InstallService`` moves it into the
  virtual environment's folder (``sys.exec_prefix``, ``LocatePythonServiceExe``), where Python finds
  ``pyvenv.cfg`` and so the environment's packages. Windows must also find ``python3XX.dll`` and
  ``pywintypes3XX.dll`` there, so ``install`` copies them beside it; no PATH change is needed.
* The class string registered is this file's path plus the class name, so ``pythonservice.exe``
  imports this module from this folder.
* Start type automatic. Recovery: restart 10 seconds after every failure, however many there were
  that day (``sc failure``), also when the service stops with an error (``sc failureflag``). The
  delay never grows, so card check 3 holds even after earlier failures (expert ruling X54).
* The account is the default one (LocalSystem), as NovaDhruv's .NET services are registered
  (novadhruv ``docs/deployment-guide.md``, step 3). ``ENCRYPTION_KEY`` is the machine-wide
  variable those services already use (install guide, section 1). Nothing is added to the
  service's registry settings.
* The program's output is not captured anywhere. The service's own log files are the record.

Stopping: the service manager's stop (or shut-down) request calls :meth:`ServiceRunner.stop`,
which stops uvicorn cleanly. If the API ends any other way, or cannot start, the error is recorded
by type and place only (the service log, and one line in the Windows event log), never its message
or a traceback, and the process ends with exit code 1, so Windows' recovery actions restart it.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

# pythonservice.exe imports this module by path; make its sibling importable.
HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import servicemanager  # noqa: E402 - pywin32, after the path set-up
import win32service  # noqa: E402
import win32serviceutil  # noqa: E402
from service_runner import ServiceRunner, services_from_folder  # noqa: E402

from pulseiq_agents.platform.logs import error_fields  # noqa: E402

SERVICE_NAME = "pulseiq-agents"
DISPLAY_NAME = "Nova PulseIQ Agents"
DESCRIPTION = "PulseIQ AI agents API (Python). Port 20: HTTP 6220 on staging, 6120 on live."
ROOT = HERE.parent.parent
"""The service's folder: ``appsettings.json`` is read here and relative log folders start here."""

STOP_WAIT_HINT_MS = 30_000
RESTART_DELAYS_MS = (10_000, 10_000, 10_000)
RESET_FAILURE_COUNT_SECONDS = 86_400

_log = logging.getLogger("pulseiq_agents.service")


class PulseIqAgentsService(win32serviceutil.ServiceFramework):  # type: ignore[misc] # pywin32 is untyped
    _svc_name_ = SERVICE_NAME
    _svc_display_name_ = DISPLAY_NAME
    _svc_description_ = DESCRIPTION

    def __init__(self, args: Any) -> None:
        super().__init__(args)
        self._runner = ServiceRunner(services_from_folder(ROOT))

    def SvcStop(self) -> None:  # noqa: N802 - pywin32's name
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING, waitHint=STOP_WAIT_HINT_MS)
        self._runner.stop()

    def SvcShutdown(self) -> None:  # noqa: N802 - Windows is shutting down: stop the same way
        self.SvcStop()

    def SvcDoRun(self) -> None:  # noqa: N802 - pywin32's name
        os.chdir(ROOT)  # a service starts in System32; settings and log paths are relative to ROOT
        try:
            self._runner.run()
        except BaseException as error:  # noqa: BLE001 - recorded by type and place, then exit
            end_process_after_failure(error)


def end_process_after_failure(error: BaseException) -> None:
    """Record the failure by type and place only, then end the process with exit code 1.

    Raising instead would let pythonservice.exe write the traceback to the event log. Ending the
    process is what Windows' recovery actions restart, the same as ending it in Task Manager.
    """
    fields = error_fields(error)
    _log.error("The service ended unexpectedly; Windows will restart it", extra=fields)
    summary = ", ".join(f"{key}={value}" for key, value in fields.items())
    try:
        servicemanager.LogErrorMsg(f"{SERVICE_NAME} ended unexpectedly: {summary}")
    finally:
        logging.shutdown()
        os._exit(1)


# --- install and remove (elevated) ---------------------------------------------------------------


def install() -> None:
    class_string = win32serviceutil.GetServiceClassString(PulseIqAgentsService)
    win32serviceutil.InstallService(
        class_string,
        SERVICE_NAME,
        DISPLAY_NAME,
        startType=win32service.SERVICE_AUTO_START,
        description=DESCRIPTION,
    )
    host = Path(win32serviceutil.LocateSpecificServiceExe(SERVICE_NAME).strip('"'))
    _copy_runtime_beside(host.parent)
    actions = "/".join(f"restart/{delay}" for delay in RESTART_DELAYS_MS)
    _sc("failure", SERVICE_NAME, f"reset= {RESET_FAILURE_COUNT_SECONDS}", f"actions= {actions}")
    _sc("failureflag", SERVICE_NAME, "1")
    print(f"installed {SERVICE_NAME}: {host}, class {class_string}")  # noqa: T201 - admin command
    _sc("qc", SERVICE_NAME)
    _sc("qfailure", SERVICE_NAME)


def remove() -> None:
    win32serviceutil.RemoveService(SERVICE_NAME)
    print(f"removed {SERVICE_NAME}")  # noqa: T201 - admin command


def _copy_runtime_beside(folder: Path) -> None:
    """Python's and pywin32's DLLs beside pythonservice.exe, where Windows looks first."""
    base = Path(sys.base_exec_prefix)
    version = f"{sys.version_info.major}{sys.version_info.minor}"
    import pywintypes

    sources = [
        base / f"python{version}.dll",
        base / "python3.dll",
        base / "vcruntime140.dll",
        base / "vcruntime140_1.dll",
        Path(pywintypes.__file__),
    ]
    for source in sources:
        if source.is_file():
            shutil.copy2(source, folder / source.name)
            print(f"copied {source.name} -> {folder}")  # noqa: T201 - admin command


def _sc(*arguments: str) -> None:
    command = ["sc.exe", *" ".join(arguments).split(" ")]
    subprocess.run(command, check=True)  # noqa: S603 - fixed program, fixed arguments


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "install":
        install()
    elif len(sys.argv) == 2 and sys.argv[1] == "remove":
        remove()
    else:
        sys.exit("usage: python pulseiq_agents_service.py install|remove  (elevated)")
