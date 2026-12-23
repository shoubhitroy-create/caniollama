from unittest.mock import AsyncMock

import pytest
import respx
from typer.testing import CliRunner

from compat_check.cli import app

runner = CliRunner()


def test_version_command_runs():
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert "caniollama" in result.stdout


def test_check_fails_cleanly_when_ollama_unreachable():
    result = runner.invoke(app, ["check", "--ollama-url", "http://127.0.0.1:1"])
    assert result.exit_code == 1


@respx.mock
def test_missing_model_stops_before_submit(monkeypatch: pytest.MonkeyPatch) -> None:
    respx.get("http://ollama.test/api/version").respond(json={"version": "test"})
    chat = respx.post("http://ollama.test/api/chat").respond(
        404, json={"error": "model 'missing:latest' not found"}
    )
    submit = AsyncMock(return_value=True)
    monkeypatch.setattr("compat_check.cli.submit_result", submit)

    result = runner.invoke(
        app,
        [
            "check",
            "missing:latest",
            "--ollama-url",
            "http://ollama.test",
            "--submit",
            "--registry-url",
            "http://registry.test",
        ],
    )

    assert result.exit_code == 1
    assert "ollama pull missing:latest" in result.stdout
    assert chat.call_count == 1
    submit.assert_not_awaited()
