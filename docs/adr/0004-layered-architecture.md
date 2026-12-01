# 0004. Layered architecture enforced by import contracts

- Status: accepted
- Date: 2026-11-27
- Change: 0000-harness
- Amended: harness 2.0.0 (template release); the layers are declared by the project

## Context

Agents produce working code that often couples layers: domain logic that reads the clock, use cases that call HTTP directly, tests that reach into internals. Each shortcut is small; together they make the product untestable and its side effects unobservable.

Up to harness 1.4.0 the template fixed the layers of every product (`app > scheduler > agent > usecases > domain`, `infra`). A scheduler and an LLM layer are properties of one product, not of the harness; a second product without either had to carry them or fight the checks.

## Decision

The package `orderguard` is layered, and the project declares its layers in `config/architecture.toml`:

- `[layers] order`: layers from top to bottom; a layer imports only layers below it. The first is the composition root (entry points, wiring of adapters to ports).
- `[layers] adapters`: the package with adapters that implement ports (I/O, network, clock, SDKs); imported only by the composition root, and it imports only the pure layers.
- `[layers] pure`: layers that import only the standard library and themselves (domain models, rules and ports).
- `[layers] testing`: the public test-facing package (`orderguard.testing`); it may import anything, nothing in `src` imports it.
- `[llm] enabled`: whether the product calls an LLM; it activates INV-009, INV-010 and INV-013.

Every package in `src/orderguard/` must be declared. The template ships an empty declaration and a package with only `testing`; the first change of the product proposes its architecture in an ADR of the project and declares it, and the owner approves it at gate 2.

Enforcement: `harness/checks/layers.py` derives import-linter contracts from the declaration (layers, only the composition root imports the adapters, the adapters import only pure layers, nothing imports `testing`), and AST architecture tests in `tests/architecture/` check what import-linter cannot express (undeclared packages, pure layers stdlib only, clock, randomness, network and subprocess use, LLM SDKs and prompt locations, acceptance test imports). pyright runs strict on all of `src/orderguard`; exceptions for untyped third-party libraries in the adapter package require an ADR.

## Consequences

- The core is testable with fakes from `orderguard.testing`; adapters can be swapped without touching it.
- The harness makes no assumption about the product's shape; a product with a command line and no LLM and a product with a scheduler and an LLM use the same template.
- An empty declaration with an empty package passes; the first package added fails until it is declared, so the shape is always an explicit, approved decision.
- Some code needs explicit ports where a direct call would be shorter.

## Alternatives considered

- No enforced layering, rely on review: does not survive unattended sessions.
- Fixed layers in the template (until 1.4.0): every product inherits the first product's shape.
- A Copier question for optional layers: the shape is then chosen once, at copy time, by whoever runs Copier, instead of in a reviewed change.
- Hexagonal naming (`ports`, `adapters`) as top-level packages: equivalent, and expressible with the declaration.
