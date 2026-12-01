"""Shared pytest configuration for every test suite in this repository.

- Registers the traceability markers `req(id)` and `feature(id)` and validates their arguments.
  Unknown markers fail the run because pytest runs with `--strict-markers`.
- Blocks network access in every test (INV-012): inet socket connects and DNS lookups raise.
"""

from __future__ import annotations

import re
import socket
from collections.abc import Iterator
from typing import Any

import pytest

REQ_ID = re.compile(r"^REQ-[A-Z]+-\d{3}$")
FEATURE_ID = re.compile(r"^F\d{3,}$")

_ID_MARKERS: dict[str, re.Pattern[str]] = {"req": REQ_ID, "feature": FEATURE_ID}


class NetworkAccessError(RuntimeError):
    """Raised when a test tries to reach the network (INV-012)."""


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "req(id): the requirement this test verifies, for example req('REQ-CORE-001').",
    )
    config.addinivalue_line(
        "markers",
        "feature(id): the feature this test belongs to, for example feature('F001').",
    )


def _marker_errors(item: pytest.Item) -> list[str]:
    errors: list[str] = []
    for name, pattern in _ID_MARKERS.items():
        for mark in item.iter_markers(name=name):
            if mark.kwargs or len(mark.args) != 1:
                errors.append(f"{item.nodeid}: @{name} takes exactly one positional id")
                continue
            value = mark.args[0]
            if not isinstance(value, str) or not pattern.fullmatch(value):
                errors.append(f"{item.nodeid}: @{name}({value!r}) does not match {pattern.pattern}")
    return errors


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    del config
    errors = [error for item in items for error in _marker_errors(item)]
    if errors:
        raise pytest.UsageError("Invalid traceability markers:\n  " + "\n  ".join(errors))


_INET_FAMILIES = {socket.AF_INET, socket.AF_INET6}


def _blocked(*args: Any, **kwargs: Any) -> Any:
    del args, kwargs
    raise NetworkAccessError("Network access is not allowed in tests (INV-012).")


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Fail any attempt to open an inet connection or resolve a host name."""
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex

    def guarded_connect(self: socket.socket, address: Any) -> None:
        if self.family in _INET_FAMILIES:
            _blocked()
        original_connect(self, address)

    def guarded_connect_ex(self: socket.socket, address: Any) -> int:
        if self.family in _INET_FAMILIES:
            _blocked()
        return original_connect_ex(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", _blocked)
    monkeypatch.setattr(socket, "gethostbyname", _blocked)
    yield
