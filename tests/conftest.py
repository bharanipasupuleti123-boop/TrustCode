"""Use only repository-owned trusted snippets in tests that execute code."""

import pytest


@pytest.fixture(autouse=True)
def enable_trusted_test_execution(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRUSTCODE_ALLOW_UNSANDBOXED_EXECUTION", "1")
