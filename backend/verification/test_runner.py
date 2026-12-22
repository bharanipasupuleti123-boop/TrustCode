"""Run structured tests in disposable, OS-isolated Linux workers."""

from __future__ import annotations

import json
import math
import ntpath
import os
import signal
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any


_VALID_STATUSES = {"PASSED", "FAILED", "ERROR", "TIMEOUT", "NOT_RUN"}
_VERIFICATION_STATUSES = {
    "PASSED": "PASS",
    "FAILED": "FAIL",
    "ERROR": "ERROR",
    "TIMEOUT": "NOT_EXECUTED",
    "NOT_RUN": "NOT_EXECUTED",
}
_WINDOWS_CREATE_SUSPENDED = 0x00000004
_WORKER_MEMORY_LIMIT_BYTES = 512 * 1024 * 1024
_MAX_VERIFICATION_EXECUTION_SECONDS = 120.0
_MAX_VERIFICATION_OUTPUT_BYTES = 2_500_000
# This path is a private tmpfs within Bubblewrap, not host temporary storage.
_SANDBOX_TMPFS = "/tmp"  # nosec B108
__test__ = False


def _sandbox_runtime() -> tuple[str | None, str | None, str]:
    if sys.platform != "linux":
        return None, None, "OS-isolated execution is supported only on Linux."

    # Bubblewrap maps its user namespace to the caller. A host-root service
    # would therefore give the worker an identity backed by host UID 0.
    if os.geteuid() == 0:
        return (
            None,
            None,
            "OS-isolated execution is disabled when the API runs as host root.",
        )

    bubblewrap = shutil.which("bwrap")
    if bubblewrap is None:
        return None, None, "Bubblewrap is required for OS-isolated test execution."

    base_executable = Path(
        getattr(sys, "_base_executable", sys.executable),
    ).resolve()
    if not base_executable.is_relative_to(Path("/usr")):
        return (
            None,
            None,
            "The active Python runtime is outside the read-only /usr sandbox mount.",
        )
    if Path(__file__).resolve().is_relative_to(Path("/usr")):
        return (
            None,
            None,
            "The TrustCode installation must be outside the read-only /usr sandbox mount.",
        )
    return bubblewrap, str(base_executable), ""


def _bubblewrap_isolation_arguments(bubblewrap: str) -> list[str]:
    """Return the common namespace and read-only system mount arguments."""
    command = [
        bubblewrap,
        "--unshare-user",
        "--unshare-ipc",
        "--unshare-pid",
        "--unshare-net",
        "--unshare-uts",
        "--disable-userns",
        "--cap-drop",
        "ALL",
        "--as-pid-1",
        "--die-with-parent",
        "--new-session",
    ]
    for mount in (Path("/usr"), Path("/lib"), Path("/lib64")):
        if not mount.exists():
            continue
        if mount.is_symlink():
            command.extend(["--symlink", os.readlink(mount), str(mount)])
        else:
            command.extend(["--ro-bind", str(mount), str(mount)])

    loader_cache = Path("/etc/ld.so.cache")
    if loader_cache.is_file():
        command.extend(["--ro-bind", str(loader_cache), str(loader_cache)])
    return command


@lru_cache(maxsize=4)
def _probe_sandbox(bubblewrap: str, python_executable: str) -> bool:
    """Run the actual worker with trusted probe code inside its configured sandbox."""
    try:
        host_namespaces = {
            namespace: os.readlink(f"/proc/self/ns/{namespace}")
            for namespace in ("mnt", "net", "pid", "user", "uts", "ipc")
        }
    except OSError:
        return False

    try:
        with tempfile.TemporaryDirectory(prefix="trustcode-sandbox-probe-") as directory:
            source_file = Path(directory) / "probe.py"
            source_file.write_text(
                "import os\n"
                "def _trustcode_sandbox_probe():\n"
                f"    expected = {host_namespaces!r}\n"
                "    assert os.getpid() == 1\n"
                "    assert all(\n"
                "        os.readlink('/proc/self/ns/' + name) != value\n"
                "        for name, value in expected.items()\n"
                "    )\n"
                "    for path in ('/workspace/probe', '/tmp/probe'):\n"
                "        with open(path, 'w', encoding='utf-8') as probe_file:\n"
                "            probe_file.write('ok')\n"
                "    return 'sandbox-ready'\n",
                encoding="utf-8",
            )
            status, actual, _, _, _, _ = _run_worker(
                source_file,
                "_trustcode_sandbox_probe",
                json.dumps({"args": []}),
                5.0,
            )
    except OSError:
        return False
    return status == "PASSED" and actual == "sandbox-ready"


def execution_sandbox_status() -> dict[str, Any]:
    """Report only whether the required isolated worker can start on this host."""
    bubblewrap, python_executable, runtime_reason = _sandbox_runtime()
    enabled = (
        bubblewrap is not None
        and python_executable is not None
        and _probe_sandbox(bubblewrap, python_executable)
    )
    reason = None if enabled else runtime_reason or (
        "The Bubblewrap isolation probe failed; submitted tests will not run."
    )
    return {
        "enabled": enabled,
        "operational": enabled,
        "isolation": (
            "bubblewrap-private-filesystem-network-and-process-namespaces"
            if enabled
            else "disabled-no-supported-sandbox"
        ),
        "reason": reason,
    }


def _worker_environment(work_dir: Path) -> dict[str, str]:
    """Pass only runtime essentials, never the API's inherited secrets."""
    if os.name == "nt":
        system_root = os.environ.get("SystemRoot", r"C:\Windows")
        system_directory = str(Path(system_root) / "System32")
        return {
            "SystemRoot": system_root,
            "WINDIR": system_root,
            "PATH": system_directory,
            "TEMP": str(work_dir),
            "TMP": str(work_dir),
        }
    return {
        "PATH": os.defpath,
        "HOME": str(work_dir),
        "TMPDIR": str(work_dir),
        "TMP": str(work_dir),
        "TEMP": str(work_dir),
    }


@dataclass(frozen=True)
class TestResult:
    """Outcome and provenance for one submitted test case.

    ``status`` retains existing TrustCode API values. ``verification_status``
    exposes PASS/FAIL/ERROR/NOT_EXECUTED for requirement evidence consumers.
    """

    test_id: str | None
    requirement_id: str | None
    status: str
    expected_output: Any
    actual_output: Any
    error_message: str | None
    execution_duration_seconds: float
    source_file: str
    run_id: str
    expected_behavior_valid: bool | None
    function: str | None = None
    sub_requirement_id: str | None = None
    stdout: str = ""
    stderr: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Return legacy and canonical status fields as a plain dictionary."""
        result = asdict(self)
        result["verification_status"] = _VERIFICATION_STATUSES[self.status]
        return result


def _result(
    *,
    test_id: str | None,
    requirement_id: str | None,
    status: str,
    expected_output: Any,
    source_file: str,
    run_id: str,
    actual_output: Any = None,
    error_message: str | None = None,
    duration: float = 0.0,
    expected_behavior_valid: bool | None = None,
    function: str | None = None,
    sub_requirement_id: str | None = None,
    stdout: str = "",
    stderr: str = "",
) -> dict[str, Any]:
    if status not in _VALID_STATUSES:
        raise ValueError(f"Unsupported test status: {status}")
    return TestResult(
        test_id=test_id,
        requirement_id=requirement_id,
        status=status,
        expected_output=expected_output,
        actual_output=actual_output,
        error_message=error_message,
        execution_duration_seconds=duration,
        source_file=source_file,
        run_id=run_id,
        expected_behavior_valid=expected_behavior_valid,
        function=function,
        sub_requirement_id=sub_requirement_id,
        stdout=stdout,
        stderr=stderr,
    ).to_dict()


class _WindowsProcessJob:
    """Contain a worker and its descendants in a kill-on-close Windows job."""

    def __init__(self, process_id: int, timeout: float) -> None:
        import ctypes
        from ctypes import wintypes

        class BasicLimitInformation(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_longlong),
                ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class IoCounters(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_ulonglong),
                ("WriteOperationCount", ctypes.c_ulonglong),
                ("OtherOperationCount", ctypes.c_ulonglong),
                ("ReadTransferCount", ctypes.c_ulonglong),
                ("WriteTransferCount", ctypes.c_ulonglong),
                ("OtherTransferCount", ctypes.c_ulonglong),
            ]

        class ExtendedLimitInformation(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", BasicLimitInformation),
                ("IoInfo", IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        class BasicAccountingInformation(ctypes.Structure):
            _fields_ = [
                ("TotalUserTime", ctypes.c_longlong),
                ("TotalKernelTime", ctypes.c_longlong),
                ("ThisPeriodTotalUserTime", ctypes.c_longlong),
                ("ThisPeriodTotalKernelTime", ctypes.c_longlong),
                ("TotalPageFaultCount", wintypes.DWORD),
                ("TotalProcesses", wintypes.DWORD),
                ("ActiveProcesses", wintypes.DWORD),
                ("TotalTerminatedProcesses", wintypes.DWORD),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.SetInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        kernel32.SetInformationJobObject.restype = wintypes.BOOL
        kernel32.OpenProcess.argtypes = [
            wintypes.DWORD,
            wintypes.BOOL,
            wintypes.DWORD,
        ]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.AssignProcessToJobObject.argtypes = [
            wintypes.HANDLE,
            wintypes.HANDLE,
        ]
        kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
        kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel32.TerminateJobObject.restype = wintypes.BOOL
        kernel32.QueryInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.QueryInformationJobObject.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            raise ctypes.WinError(ctypes.get_last_error())

        limits = ExtendedLimitInformation()
        limits.BasicLimitInformation.LimitFlags = (
            0x00000002  # JOB_OBJECT_LIMIT_PROCESS_TIME
            | 0x00000008  # JOB_OBJECT_LIMIT_ACTIVE_PROCESS
            | 0x00000100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
            | 0x00000200  # JOB_OBJECT_LIMIT_JOB_MEMORY
            | 0x00002000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        )
        limits.BasicLimitInformation.PerProcessUserTimeLimit = (
            (math.ceil(timeout) + 1) * 10_000_000
        )
        limits.BasicLimitInformation.ActiveProcessLimit = 1
        limits.ProcessMemoryLimit = _WORKER_MEMORY_LIMIT_BYTES
        limits.JobMemoryLimit = _WORKER_MEMORY_LIMIT_BYTES
        if not kernel32.SetInformationJobObject(
            job,
            9,  # JobObjectExtendedLimitInformation
            ctypes.byref(limits),
            ctypes.sizeof(limits),
        ):
            error = OSError(
                "SetInformationJobObject failed: "
                f"{ctypes.WinError(ctypes.get_last_error())}",
            )
            kernel32.CloseHandle(job)
            raise error

        process_handle = kernel32.OpenProcess(
            0x0100 | 0x0001,  # PROCESS_SET_QUOTA | PROCESS_TERMINATE
            False,
            process_id,
        )
        if not process_handle:
            error = OSError(
                f"OpenProcess failed: {ctypes.WinError(ctypes.get_last_error())}",
            )
            kernel32.CloseHandle(job)
            raise error
        try:
            if not kernel32.AssignProcessToJobObject(job, process_handle):
                raise OSError(
                    "AssignProcessToJobObject failed: "
                    f"{ctypes.WinError(ctypes.get_last_error())}",
                )
        except Exception:
            kernel32.CloseHandle(job)
            raise
        finally:
            kernel32.CloseHandle(process_handle)

        self._ctypes = ctypes
        self._kernel32 = kernel32
        self._handle = job
        self._accounting_type = BasicAccountingInformation

    def close(self) -> str | None:
        """Close the job, terminating any process still assigned to it."""
        handle = self._handle
        self._handle = None
        if not handle:
            return None

        errors: list[str] = []
        if not self._kernel32.TerminateJobObject(handle, 1):
            errors.append(
                "Could not terminate the worker process job: "
                f"{self._ctypes.WinError(self._ctypes.get_last_error())}",
            )
        else:
            deadline = time.monotonic() + 5
            inactive_since: float | None = None
            while True:
                accounting = self._accounting_type()
                returned_length = self._ctypes.c_ulong()
                if not self._kernel32.QueryInformationJobObject(
                    handle,
                    1,  # JobObjectBasicAccountingInformation
                    self._ctypes.byref(accounting),
                    self._ctypes.sizeof(accounting),
                    self._ctypes.byref(returned_length),
                ):
                    errors.append(
                        "Could not query worker process-job status: "
                        f"{self._ctypes.WinError(self._ctypes.get_last_error())}",
                    )
                    break
                if accounting.ActiveProcesses == 0:
                    if inactive_since is None:
                        inactive_since = time.monotonic()
                    elif time.monotonic() - inactive_since >= 0.1:
                        break
                else:
                    inactive_since = None
                if time.monotonic() >= deadline:
                    errors.append(
                        "Worker descendants did not exit within 5 seconds.",
                    )
                    break
                time.sleep(0.01)

        if not self._kernel32.CloseHandle(handle):
            errors.append(
                "Could not close the worker process job: "
                f"{self._ctypes.WinError(self._ctypes.get_last_error())}",
            )
        return "; ".join(errors) if errors else None

    def resume(self, process_id: int) -> None:
        """Resume a worker only after it has joined this containment job."""
        ntdll = self._ctypes.WinDLL("ntdll", use_last_error=True)
        resume_process = ntdll.NtResumeProcess
        resume_process.argtypes = [self._ctypes.c_void_p]
        resume_process.restype = self._ctypes.c_long
        process_handle = self._kernel32.OpenProcess(
            0x0800,  # PROCESS_SUSPEND_RESUME
            False,
            process_id,
        )
        if not process_handle:
            raise self._ctypes.WinError(self._ctypes.get_last_error())
        try:
            status = resume_process(process_handle)
            if status != 0:
                raise OSError(
                    f"NtResumeProcess failed with NTSTATUS 0x{status & 0xFFFFFFFF:08X}.",
                )
        finally:
            self._kernel32.CloseHandle(process_handle)


def _terminate_process_tree(
    process: subprocess.Popen[bytes],
    windows_job: _WindowsProcessJob | None,
) -> list[str]:
    """Terminate the worker's process group and reap its main process."""
    errors: list[str] = []
    if os.name == "nt":
        if windows_job is not None:
            error = windows_job.close()
            if error is not None:
                errors.append(error)
        elif process.poll() is None:
            try:
                result = subprocess.run(
                    [
                        _windows_taskkill_executable(),
                        "/PID",
                        str(process.pid),
                        "/T",
                        "/F",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                if result.returncode != 0 and process.poll() is None:
                    detail = result.stderr.strip() or result.stdout.strip()
                    errors.append(
                        "Could not terminate the worker process tree with taskkill"
                        + (f": {detail}" if detail else "."),
                    )
            except (OSError, subprocess.SubprocessError) as exc:
                errors.append(
                    f"Could not terminate the worker process tree: "
                    f"{type(exc).__name__}: {exc}",
                )
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except OSError as exc:
            errors.append(
                f"Could not terminate the worker process group: "
                f"{type(exc).__name__}: {exc}",
            )

    if process.poll() is None:
        try:
            process.kill()
        except OSError as exc:
            errors.append(f"Could not terminate the worker process: {exc}")

    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        errors.append("The worker process did not exit after termination.")
    except OSError as exc:
        errors.append(f"Could not reap the worker process: {exc}")
    if os.name != "nt":
        deadline = time.monotonic() + 5
        while True:
            try:
                os.killpg(process.pid, 0)
            except ProcessLookupError:
                break
            except OSError as exc:
                errors.append(
                    f"Could not verify worker process-group cleanup: "
                    f"{type(exc).__name__}: {exc}",
                )
                break
            if time.monotonic() >= deadline:
                errors.append("Worker descendants remained after termination.")
                break
            time.sleep(0.01)
    return errors


def _windows_taskkill_executable() -> str:
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    return ntpath.join(system_root, "System32", "taskkill.exe")


def _bubblewrap_command(
    bubblewrap: str,
    python_executable: str,
    worker_script: Path,
    source_file: Path,
    result_file: Path,
    function: str,
    timeout: float,
) -> list[str]:
    """Build an argument-only Bubblewrap command with no host home or network."""
    command = _bubblewrap_isolation_arguments(bubblewrap)
    command.extend(
        [
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--size",
            "67108864",
            "--tmpfs",
            "/workspace",
            "--size",
            "16777216",
            "--tmpfs",
            _SANDBOX_TMPFS,
            "--ro-bind",
            str(source_file),
            "/submission.py",
            "--bind",
            str(result_file),
            "/result.json",
            "--chdir",
            "/workspace",
            "--ro-bind",
            str(worker_script),
            "/worker.py",
            "--clearenv",
            "--setenv",
            "HOME",
            "/workspace",
            "--setenv",
            "TMPDIR",
            _SANDBOX_TMPFS,
            "--setenv",
            "TMP",
            _SANDBOX_TMPFS,
            "--setenv",
            "TEMP",
            _SANDBOX_TMPFS,
            "--setenv",
            "PATH",
            "/usr/bin",
            "--",
            python_executable,
            "-I",
            "-S",
            "/worker.py",
            "/submission.py",
            function,
            "/result.json",
            str(timeout),
        ],
    )
    return command


def _validate_case(case: Any) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(case, Mapping):
        return None, "Each test case must be a mapping."

    test_id = case.get("test_id")
    if not isinstance(test_id, str) or not test_id.strip():
        return None, "test_id must be a non-empty string."

    requirement_id = case.get("requirement_id")
    if requirement_id is not None and (
        not isinstance(requirement_id, str) or not requirement_id.strip()
    ):
        return None, "requirement_id must be a non-empty string when supplied."

    function = case.get("function")
    if not isinstance(function, str) or not function.strip():
        return None, "function must be a non-empty string."

    args = case.get("args")
    if not isinstance(args, list):
        return None, "args must be a list."
    if "expected" not in case:
        return None, "expected is required."
    expected_behavior_valid = case.get("expected_behavior_valid")
    if expected_behavior_valid is not None and not isinstance(
        expected_behavior_valid,
        bool,
    ):
        return None, "expected_behavior_valid must be a boolean when supplied."
    sub_requirement_id = case.get("sub_requirement_id")
    if sub_requirement_id is not None and (
        not isinstance(sub_requirement_id, str) or not sub_requirement_id.strip()
    ):
        return None, "sub_requirement_id must be a non-empty string when supplied."
    if sub_requirement_id is not None and not requirement_id:
        return None, "sub_requirement_id requires a requirement_id."

    try:
        encoded = json.dumps(
            {"args": args, "expected": case["expected"]},
            allow_nan=False,
        )
    except (TypeError, ValueError, OverflowError, RecursionError) as exc:
        return None, f"Test inputs must be JSON-serializable: {exc}"

    return {
        "test_id": test_id,
        "requirement_id": requirement_id,
        "function": function,
        "args_json": encoded,
        "expected": case["expected"],
        "expected_behavior_valid": expected_behavior_valid,
        "sub_requirement_id": sub_requirement_id,
    }, None


def _run_worker(
    source_file: Path,
    function: str,
    args_json: str,
    timeout: float,
) -> tuple[str, Any, str | None, float, str, str]:
    """Return outcome, value, error, duration, captured stdout and stderr."""
    bubblewrap, python_executable, sandbox_error = _sandbox_runtime()
    if bubblewrap is None or python_executable is None:
        return "NOT_RUN", None, sandbox_error, 0.0, "", ""

    worker_script = Path(__file__).with_name("_test_worker.py").resolve()
    started_at = time.monotonic()
    timed_out = False

    try:
        with tempfile.TemporaryDirectory(prefix="trustcode-test-") as work_dir:
            isolated_source = Path(work_dir) / "submission.py"
            result_file = Path(work_dir) / "worker-result.json"
            shutil.copyfile(source_file, isolated_source)
            result_file.touch()

            process: subprocess.Popen[bytes] | None = None
            windows_job: _WindowsProcessJob | None = None
            try:
                popen_options: dict[str, Any] = {}
                if os.name == "nt":
                    popen_options["creationflags"] = (
                        subprocess.CREATE_NEW_PROCESS_GROUP
                        | _WINDOWS_CREATE_SUSPENDED
                    )
                else:
                    popen_options["start_new_session"] = True
                process = subprocess.Popen(
                    _bubblewrap_command(
                        bubblewrap,
                        python_executable,
                        worker_script,
                        isolated_source,
                        result_file,
                        function,
                        timeout,
                    ),
                    cwd=work_dir,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    env=_worker_environment(Path(work_dir)),
                    **popen_options,
                )
            except OSError as exc:
                return (
                    "ERROR",
                    None,
                    f"Could not start verification worker: {type(exc).__name__}: {exc}",
                    0.0,
                    "",
                    "",
                )

            if os.name == "nt":
                try:
                    windows_job = _WindowsProcessJob(process.pid, timeout)
                    windows_job.resume(process.pid)
                except (OSError, AttributeError) as exc:
                    if windows_job is not None:
                        windows_job.close()
                        windows_job = None
                    process.kill()
                    process.communicate()
                    return (
                        "ERROR",
                        None,
                        "Could not establish Windows worker-process containment; "
                        f"submitted code was not executed: {type(exc).__name__}: {exc}",
                        time.monotonic() - started_at,
                        "",
                        "",
                    )

            try:
                process.communicate(
                    input=args_json.encode("utf-8"),
                    timeout=timeout,
                )
            except subprocess.TimeoutExpired:
                timed_out = True
                cleanup_errors = _terminate_process_tree(process, windows_job)
                windows_job = None
                try:
                    process.communicate()
                except (OSError, subprocess.SubprocessError) as exc:
                    cleanup_errors.append(
                        f"Could not finish worker communication: "
                        f"{type(exc).__name__}: {exc}",
                    )
                message = f"Execution exceeded the {timeout:g} second timeout."
                if cleanup_errors:
                    message += " Process cleanup issues: " + "; ".join(cleanup_errors)
                return (
                    "TIMEOUT",
                    None,
                    message,
                    time.monotonic() - started_at,
                    "",
                    "",
                )
            except (OSError, subprocess.SubprocessError) as exc:
                cleanup_errors = _terminate_process_tree(process, windows_job)
                windows_job = None
                try:
                    process.communicate()
                except (OSError, subprocess.SubprocessError) as cleanup_exc:
                    cleanup_errors.append(
                        f"Could not finish worker communication: "
                        f"{type(cleanup_exc).__name__}: {cleanup_exc}",
                    )
                message = (
                    f"Could not communicate with verification worker: "
                    f"{type(exc).__name__}: {exc}"
                )
                if cleanup_errors:
                    message += " Process cleanup issues: " + "; ".join(cleanup_errors)
                return (
                    "ERROR",
                    None,
                    message,
                    time.monotonic() - started_at,
                    "",
                    "",
                )

            cleanup_errors = _terminate_process_tree(process, windows_job)
            windows_job = None
            if cleanup_errors:
                return (
                    "ERROR",
                    None,
                    "Could not clean up verification worker processes: "
                    + "; ".join(cleanup_errors),
                    time.monotonic() - started_at,
                    "",
                    "",
                )

            duration = time.monotonic() - started_at
            if not result_file.is_file():
                return (
                    "ERROR",
                    None,
                    "Verification worker exited without a result "
                    f"(exit code {process.returncode}).",
                    duration,
                    "",
                    "",
                )

            try:
                worker_result = json.loads(result_file.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                return (
                    "ERROR",
                    None,
                    f"Could not read verification worker result: "
                    f"{type(exc).__name__}: {exc}",
                    duration,
                    "",
                    "",
                )

            if not isinstance(worker_result, dict):
                return (
                    "ERROR",
                    None,
                    "Worker result must be a JSON object.",
                    duration,
                    "",
                    "",
                )
            stdout = worker_result.get("stdout", "")
            stderr = worker_result.get("stderr", "")
            stdout = stdout if isinstance(stdout, str) else ""
            stderr = stderr if isinstance(stderr, str) else ""
            outcome = worker_result.get("outcome")
            if outcome == "ok":
                return "PASSED", worker_result.get("actual"), None, duration, stdout, stderr
            if outcome == "missing_function":
                return (
                    "ERROR",
                    None,
                    worker_result.get("error_message", "Function was not found."),
                    duration,
                    stdout,
                    stderr,
                )
            return (
                "ERROR",
                None,
                worker_result.get("error_message", "Submitted code raised an error."),
                duration,
                stdout,
                stderr,
            )
    except OSError as exc:
        if timed_out:
            return (
                "TIMEOUT",
                None,
                f"Execution exceeded the {timeout:g} second timeout; temporary "
                f"workspace cleanup was incomplete: {type(exc).__name__}: {exc}",
                time.monotonic() - started_at,
                "",
                "",
            )
        return (
            "ERROR",
            None,
            "Could not prepare or clean up verification worker directory: "
            f"{type(exc).__name__}: {exc}",
            time.monotonic() - started_at,
            "",
            "",
        )


def run_tests(
    source_file: str | Path,
    test_cases: Sequence[Mapping[str, Any]],
    timeout: float = 5.0,
    *,
    run_id: str | None = None,
) -> list[dict[str, Any]]:
    """Run each structured case in its own timed worker process.

    Each case uses ``test_id``, ``function``, ``args`` (a positional-argument
    list), and ``expected``. ``requirement_id`` is optional and is never
    synthesized. Cases are returned in input order as dictionaries containing
    status, expected/actual output, error, duration, source path, and run ID.

    Invalid runner-level arguments raise ``TypeError`` or ``ValueError``.
    Invalid individual cases and source/runtime problems instead produce an
    ``ERROR`` result, preserving one result per input case.
    """
    if isinstance(test_cases, (str, bytes)) or not isinstance(test_cases, Sequence):
        raise TypeError("test_cases must be a sequence of structured test cases.")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise TypeError("timeout must be a positive finite number of seconds.")
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be a positive finite number of seconds.")
    try:
        source_path = Path(source_file).expanduser().resolve()
    except (TypeError, ValueError) as exc:
        raise TypeError("source_file must be a filesystem path.") from exc

    source_display = str(source_path)
    if run_id is not None and (not isinstance(run_id, str) or not run_id.strip()):
        raise ValueError("run_id must be a non-empty string when supplied.")
    run_id = run_id.strip() if run_id is not None else str(uuid.uuid4())
    results: list[dict[str, Any]] = []
    execution_deadline = time.monotonic() + _MAX_VERIFICATION_EXECUTION_SECONDS
    output_bytes_used = 0
    output_budget_exhausted = False
    sandbox_status = (
        execution_sandbox_status()
        if test_cases
        else {"enabled": False, "reason": None}
    )

    for case in test_cases:
        valid_case, validation_error = _validate_case(case)
        test_id = case.get("test_id") if isinstance(case, Mapping) else None
        if not isinstance(test_id, str) or not test_id.strip():
            test_id = None
        requirement_id = (
            case.get("requirement_id") if isinstance(case, Mapping) else None
        )
        if not isinstance(requirement_id, str) or not requirement_id.strip():
            requirement_id = None
        expected = case.get("expected") if isinstance(case, Mapping) else None
        function = case.get("function") if isinstance(case, Mapping) else None
        if not isinstance(function, str) or not function.strip():
            function = None
        sub_requirement_id = (
            case.get("sub_requirement_id") if isinstance(case, Mapping) else None
        )
        if not isinstance(sub_requirement_id, str) or not sub_requirement_id.strip():
            sub_requirement_id = None

        if validation_error is not None:
            results.append(
                _result(
                    test_id=test_id,
                    requirement_id=requirement_id,
                    status="ERROR",
                    expected_output=expected,
                    error_message=validation_error,
                    source_file=source_display,
                    run_id=run_id,
                    expected_behavior_valid=(
                        case.get("expected_behavior_valid")
                        if isinstance(case, Mapping)
                        and isinstance(case.get("expected_behavior_valid"), bool)
                        else None
                    ),
                    function=function,
                    sub_requirement_id=sub_requirement_id,
                )
            )
            continue

        if not source_path.is_file():
            results.append(
                _result(
                    test_id=valid_case["test_id"],
                    requirement_id=valid_case["requirement_id"],
                    status="ERROR",
                    expected_output=valid_case["expected"],
                    error_message=f"Source file does not exist: {source_display}",
                    source_file=source_display,
                    run_id=run_id,
                    expected_behavior_valid=valid_case["expected_behavior_valid"],
                    function=valid_case["function"],
                    sub_requirement_id=valid_case["sub_requirement_id"],
                )
            )
            continue

        if not sandbox_status["enabled"]:
            results.append(
                _result(
                    test_id=valid_case["test_id"],
                    requirement_id=valid_case["requirement_id"],
                    status="NOT_RUN",
                    expected_output=valid_case["expected"],
                    error_message=(
                        "Execution disabled: "
                        + str(
                            sandbox_status["reason"]
                            or "the required isolated execution environment is unavailable."
                        )
                    ),
                    source_file=source_display,
                    run_id=run_id,
                    expected_behavior_valid=valid_case["expected_behavior_valid"],
                    function=valid_case["function"],
                    sub_requirement_id=valid_case["sub_requirement_id"],
                )
            )
            continue

        if output_budget_exhausted:
            results.append(
                _result(
                    test_id=valid_case["test_id"],
                    requirement_id=valid_case["requirement_id"],
                    status="NOT_RUN",
                    expected_output=valid_case["expected"],
                    error_message=(
                        "The verification output budget was exhausted; "
                        "this test was not run."
                    ),
                    source_file=source_display,
                    run_id=run_id,
                    expected_behavior_valid=valid_case["expected_behavior_valid"],
                    function=valid_case["function"],
                    sub_requirement_id=valid_case["sub_requirement_id"],
                )
            )
            continue

        remaining_budget = execution_deadline - time.monotonic()
        if remaining_budget <= 0:
            results.append(
                _result(
                    test_id=valid_case["test_id"],
                    requirement_id=valid_case["requirement_id"],
                    status="NOT_RUN",
                    expected_output=valid_case["expected"],
                    error_message=(
                        "Verification execution budget of "
                        f"{_MAX_VERIFICATION_EXECUTION_SECONDS:g} seconds was exhausted."
                    ),
                    source_file=source_display,
                    run_id=run_id,
                    expected_behavior_valid=valid_case["expected_behavior_valid"],
                    function=valid_case["function"],
                    sub_requirement_id=valid_case["sub_requirement_id"],
                )
            )
            continue

        worker_result = _run_worker(
            source_path,
            valid_case["function"],
            valid_case["args_json"],
            min(float(timeout), remaining_budget),
        )
        if len(worker_result) == 4:  # compatibility with patched legacy workers
            status, actual, error, duration = worker_result
            stdout = ""
            stderr = ""
        else:
            status, actual, error, duration, stdout, stderr = worker_result
        output_bytes = len(
            json.dumps(
                {"actual": actual, "stdout": stdout, "stderr": stderr},
                allow_nan=False,
            ).encode("utf-8"),
        )
        if status in {"PASSED", "FAILED", "ERROR"}:
            if output_bytes_used + output_bytes > _MAX_VERIFICATION_OUTPUT_BYTES:
                status = "ERROR"
                actual = None
                stdout = ""
                stderr = ""
                error = (
                    "The verification output budget of "
                    f"{_MAX_VERIFICATION_OUTPUT_BYTES} bytes was exhausted."
                )
                output_budget_exhausted = True
            else:
                output_bytes_used += output_bytes
        if status == "PASSED" and actual != valid_case["expected"]:
            status = "FAILED"
        results.append(
            _result(
                test_id=valid_case["test_id"],
                requirement_id=valid_case["requirement_id"],
                status=status,
                expected_output=valid_case["expected"],
                actual_output=actual if status in {"PASSED", "FAILED"} else None,
                error_message=error,
                source_file=source_display,
                run_id=run_id,
                duration=duration,
                expected_behavior_valid=valid_case["expected_behavior_valid"],
                function=valid_case["function"],
                sub_requirement_id=valid_case["sub_requirement_id"],
                stdout=stdout,
                stderr=stderr,
            )
        )

    return results
