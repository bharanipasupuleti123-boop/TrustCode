"""Security guard tests for sandbox startup decisions."""

from __future__ import annotations

from unittest.mock import Mock

import pytest

from backend.verification import test_runner


def test_sandbox_refuses_to_start_when_api_runs_as_host_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A root API process must never launch submitted code in Bubblewrap."""
    monkeypatch.setattr(test_runner.sys, "platform", "linux")
    monkeypatch.setattr(test_runner.os, "geteuid", lambda: 0, raising=False)
    probe = Mock(return_value=True)
    monkeypatch.setattr(test_runner, "_probe_sandbox", probe)

    status = test_runner.execution_sandbox_status()

    assert status["enabled"] is False
    assert status["operational"] is False
    assert status["reason"] == (
        "OS-isolated execution is disabled when the API runs as host root."
    )
    probe.assert_not_called()
