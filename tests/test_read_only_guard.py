"""Guard tests: this tool must never change anything in Asana.

If one of these tests fails, do not weaken it. See
docs/plans/01-asana-read-only-absicherung.md.
"""

import logging
import re
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests

from src.api import client as client_module
from src.export.state import ExportState
from src.vault.cleanup import VaultCleanup
from tests.fakes.fake_asana import FakeClock

WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")
PROJECT_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def no_network():
    """Replace the transport layer so that no test here can reach a server."""
    with patch.object(
        requests.adapters.HTTPAdapter,
        "send",
        side_effect=AssertionError("network access attempted"),
    ) as send, patch("src.api.rate_limiter.time", FakeClock()):
        yield send


@pytest.mark.parametrize("method", WRITE_METHODS + ("delete",))
def test_api_request_blocks_write_methods(method: str) -> None:
    client = client_module.AsanaApiClient("x")
    with patch.object(requests.Session, "request") as request:
        with pytest.raises(client_module.AsanaWriteBlockedError):
            client._api_request("tasks/1", method=method)
    request.assert_not_called()


@pytest.mark.parametrize("session_name", ["_session", "_download_session"])
@pytest.mark.parametrize("method", WRITE_METHODS)
def test_session_blocks_write_methods(
    session_name: str, method: str, no_network: MagicMock
) -> None:
    session = getattr(client_module.AsanaApiClient("x"), session_name)
    url = "https://example.invalid/tasks/1"

    with pytest.raises(client_module.AsanaWriteBlockedError):
        getattr(session, method.lower())(url)
    with pytest.raises(client_module.AsanaWriteBlockedError):
        session.request(method, url)
    # send() would otherwise bypass the check in request()
    with pytest.raises(client_module.AsanaWriteBlockedError):
        session.send(requests.Request(method, url).prepare())
    no_network.assert_not_called()


def test_write_methods_removed() -> None:
    for name in ("delete_task", "remove_task_from_project"):
        assert not hasattr(client_module.AsanaApiClient, name), name
    for name in ("delete_tasks_from_asana", "remove_tasks_from_project"):
        assert not hasattr(VaultCleanup, name), name


def test_no_write_calls_in_source() -> None:
    methods = "|".join(WRITE_METHODS)
    patterns = [
        re.compile(rf"""method\s*=\s*["']({methods})["']""", re.IGNORECASE),
        re.compile(rf"""\.request\(\s*["']({methods})["']""", re.IGNORECASE),
        re.compile(r"\.(post|put|patch|delete)\("),
    ]
    sources = [*(PROJECT_ROOT / "src").rglob("*.py"), *PROJECT_ROOT.glob("*.py")]
    assert sources

    offenders = [
        str(path.relative_to(PROJECT_ROOT))
        for path in sources
        if any(p.search(path.read_text(encoding="utf-8")) for p in patterns)
    ]
    assert not offenders, f"Write calls found in: {offenders}"


def test_token_not_in_logs(caplog: pytest.LogCaptureFixture) -> None:
    token = "1/secret-token"
    client = client_module.AsanaApiClient(token)
    response = requests.Response()
    response.status_code = 401
    response.url = "https://app.asana.com/api/1.0/users/me"
    response._content = b'{"errors": [{"message": "Not Authorized"}]}'

    with caplog.at_level(logging.DEBUG), patch.object(
        requests.Session, "request", return_value=response
    ):
        with pytest.raises(client_module.AsanaAuthError) as error:
            client._api_request("users/me")

    assert caplog.records
    assert token not in caplog.text
    assert token not in str(error.value)


# ---------------------------------------------------------------------------
# The token only goes to Asana
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url, expects_token",
    [
        ("https://app.asana.com/app/asana/-/get_asset?asset_id=1", True),
        ("https://example-bucket.s3.amazonaws.com/file.pdf", False),
        ("https://app.asana.com.evil.example/file.pdf", False),
        ("https://app.asana.com@evil.example/file.pdf", False),
        ("http://app.asana.com/file.pdf", False),
    ],
)
@pytest.mark.parametrize("helper", ["_download_with_retry", "_head_with_retry"])
def test_token_only_sent_to_asana(
    helper: str, url: str, expects_token: bool, no_network: MagicMock
) -> None:
    ok = requests.Response()
    ok.status_code = 200
    no_network.side_effect = None
    no_network.return_value = ok

    client = client_module.AsanaApiClient("1/secret-token")
    assert getattr(client, helper)(url) is not None

    sent = no_network.call_args.args[0]
    assert ("Authorization" in sent.headers) is expects_token


# ---------------------------------------------------------------------------
# Local cleanup proposal replaces the former Asana write functions
# ---------------------------------------------------------------------------


def test_cleanup_proposal_is_written_locally(tmp_vault: Path) -> None:
    state = ExportState(tmp_vault)
    state.mark_task_exported("111", str(tmp_vault / "Clients" / "Alice Müller.md"))
    state.save()

    report = VaultCleanup(tmp_vault).write_asana_cleanup_proposal(
        ["111", "222"], reason="duplicate | old\nentry"
    )

    assert report.parent == tmp_vault / "_Reports"
    assert re.fullmatch(r"asana-cleanup-vorschlag-\d{8}-\d{6}\.md", report.name)
    rows = [l for l in report.read_text(encoding="utf-8").splitlines() if l.startswith("| ")]
    assert (
        "| 111 | Alice Müller | https://app.asana.com/0/0/111 | duplicate \\| old entry |"
        in rows
    )
    assert (
        "| 222 | – | https://app.asana.com/0/0/222 | duplicate \\| old entry |" in rows
    )


def test_cleanup_proposal_does_not_overwrite(tmp_vault: Path) -> None:
    cleanup = VaultCleanup(tmp_vault)
    first = cleanup.write_asana_cleanup_proposal(["1"], reason="a")
    second = cleanup.write_asana_cleanup_proposal(["2"], reason="b")
    assert first != second
    assert first.exists() and second.exists()
