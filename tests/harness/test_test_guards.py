"""Self-tests for the shared pytest guards in tests/conftest.py (INV-012, traceability markers)."""

from __future__ import annotations

import socket
import tempfile
import threading
from pathlib import Path

import pytest

CONFTEST = Path(__file__).resolve().parents[1] / "conftest.py"


# --- Network guard (INV-012) -------------------------------------------------


def test_inet_connect_is_blocked() -> None:
    with pytest.raises(RuntimeError, match="INV-012"):
        socket.create_connection(("127.0.0.1", 9), timeout=1)


def test_connect_ex_is_blocked() -> None:
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock,
        pytest.raises(RuntimeError, match="INV-012"),
    ):
        sock.connect_ex(("127.0.0.1", 9))


def test_dns_lookup_is_blocked() -> None:
    with pytest.raises(RuntimeError, match="INV-012"):
        socket.getaddrinfo("example.com", 443)
    with pytest.raises(RuntimeError, match="INV-012"):
        socket.gethostbyname("example.com")


def test_unix_sockets_still_work() -> None:
    # Short directory: macOS limits AF_UNIX paths to about 104 bytes.
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        path = str(Path(directory) / "s")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            server.bind(path)
            server.listen(1)
            accepted = threading.Thread(target=lambda: server.accept()[0].close())
            accepted.start()
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.connect(path)
            accepted.join(timeout=5)


# --- Traceability markers ----------------------------------------------------


@pytest.fixture
def suite(pytester: pytest.Pytester) -> pytest.Pytester:
    pytester.makeconftest(CONFTEST.read_text(encoding="utf-8"))
    return pytester


def _run(suite: pytest.Pytester, body: str) -> pytest.RunResult:
    suite.makepyfile(test_sample="import pytest\n\n" + body)
    return suite.runpytest("--strict-markers", "-p", "no:cacheprovider")


def test_valid_markers_pass(suite: pytest.Pytester) -> None:
    result = _run(
        suite,
        "@pytest.mark.req('REQ-CORE-001')\n@pytest.mark.feature('F001')\ndef test_x():\n    pass\n",
    )
    result.assert_outcomes(passed=1)


@pytest.mark.parametrize(
    "marker",
    [
        "@pytest.mark.req('CORE-001')",
        "@pytest.mark.req('REQ-core-001')",
        "@pytest.mark.req('REQ-CORE-1')",
        "@pytest.mark.req()",
        "@pytest.mark.req('REQ-CORE-001', 'REQ-CORE-002')",
        "@pytest.mark.req(id='REQ-CORE-001')",
        "@pytest.mark.feature('1')",
    ],
)
def test_invalid_marker_arguments_fail_the_run(suite: pytest.Pytester, marker: str) -> None:
    result = _run(suite, f"{marker}\ndef test_x():\n    pass\n")
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(["*Invalid traceability markers*"])


def test_unregistered_marker_fails_the_run(suite: pytest.Pytester) -> None:
    result = _run(suite, "@pytest.mark.reqs('REQ-CORE-001')\ndef test_x():\n    pass\n")
    assert result.ret != pytest.ExitCode.OK
    result.stdout.fnmatch_lines(["*'reqs' not found in `markers`*"])
