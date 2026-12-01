"""Architecture rules applied to this repository. Each test names the invariant it enforces.

The product's shape comes from config/architecture.toml. The import-linter contracts derived
from it run in `harness/checks/layers.py` (check_all step `imports`).
"""

from __future__ import annotations

from pathlib import Path

import pytest
import rules

ROOT = Path(__file__).resolve().parents[2]


def test_inv007_architecture_declaration_is_valid() -> None:
    assert rules.declaration_is_valid(ROOT) == []


def test_inv007_every_package_is_declared() -> None:
    assert rules.every_package_is_declared(ROOT) == []


def test_inv008_clock_and_randomness_only_through_ports() -> None:
    assert rules.clock_and_randomness(ROOT) == []


def test_inv007_processes_and_network_only_in_adapters() -> None:
    assert rules.io_only_in_adapters(ROOT) == []


def test_inv009_llm_sdks_only_in_adapters_and_only_when_declared() -> None:
    assert rules.llm_sdks_only_in_adapters(ROOT) == []


def test_inv007_pure_layers_are_stdlib_only() -> None:
    assert rules.pure_layers_are_stdlib_only(ROOT) == []


def test_package_contains_only_code_schemas_and_declared_prompts() -> None:
    assert rules.package_contents(ROOT) == []


def test_inv013_prompts_have_versioned_front_matter() -> None:
    if not rules.load_settings(ROOT).declaration.llm:
        pytest.skip("INV-013 not active until config/architecture.toml declares LLM use")
    assert rules.prompts_have_versioned_front_matter(ROOT) == []


def test_acceptance_tests_use_only_the_test_facing_interface() -> None:
    assert rules.acceptance_tests_use_public_interface(ROOT) == []


def test_copy_catalogue_no_literals_in_code() -> None:
    assert rules.no_copy_literals_outside_copy(ROOT) == []


def test_modules_stay_small() -> None:
    assert rules.module_size_limit(ROOT) == []
