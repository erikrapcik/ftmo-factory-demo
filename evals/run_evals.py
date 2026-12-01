"""Product-agnostic eval runner (ADR 0008, INV-013).

Usage:
  .venv/bin/python evals/run_evals.py --offline [--scenario ID ...] [--k N] [--json]
  .venv/bin/python evals/run_evals.py --online  [--scenario ID ...] [--k N] [--json]
      [--target module:function] [--judge module:function]
      [--baseline PATH] [--threshold X] [--update-baseline] [--no-results]

Scenarios are TOML files in evals/scenarios/ validated by harness/schemas/eval_scenario.schema.json.
The target is `[tool.harness.evals] target = "module:function"` with the signature

    target(scenario: dict, context: dict) -> str

where context = {"mode": "offline" | "online", "run": <0-based index>, "fixtures_dir": <path>}.
In offline mode the target must use its scripted model and never call a real LLM.

Each scenario runs k times. A run passes when every code grader passes (contains,
not_contains, regex, json_schema, max_chars, json_eq, json_list_has, json_list_len,
max_sentences, no_dashes) and, in online mode with a judge configured,
the judge's score reaches min_score. Per scenario: pass^k = 1 if all k runs pass (the
reliability measure), pass@k = 1 if at least one passes. Aggregates are means over
scenarios. Results go to evals/results/<timestamp>.jsonl. The run fails (exit 1) when the
aggregate pass^k or any scenario's pass^k is more than `threshold` below the baseline of the
same mode in evals/baseline.json. `--update-baseline` (owner only) records the current run.

Exit codes: 0 ok, 1 regression or failed scenarios with no baseline, 2 usage error.
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib
import json
import os
import re
import string
import sys
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT_DEFAULT = Path(__file__).resolve().parents[1]
SCHEMA = Path(__file__).resolve().parents[1] / "harness/schemas/eval_scenario.schema.json"
DEFAULT_THRESHOLD = 0.05

Target = Callable[[dict[str, Any], dict[str, Any]], str]
Judge = Callable[[str], str]


class UsageError(Exception):
    pass


@dataclass
class RunResult:
    scenario: str
    run: int
    passed: bool
    checks: list[dict[str, Any]]
    judge: dict[str, Any] | None
    output: str
    error: str | None = None


@dataclass
class ScenarioResult:
    id: str
    k: int
    runs: list[RunResult] = field(default_factory=list)

    @property
    def passes(self) -> int:
        return sum(1 for run in self.runs if run.passed)

    @property
    def pass_pow_k(self) -> float:
        return 1.0 if self.runs and self.passes == len(self.runs) else 0.0

    @property
    def pass_at_k(self) -> float:
        return 1.0 if self.passes > 0 else 0.0


def load_config(root: Path) -> dict[str, Any]:
    path = root / "pyproject.toml"
    if not path.exists():
        return {}
    with path.open("rb") as handle:
        return tomllib.load(handle).get("tool", {}).get("harness", {}).get("evals", {})


def load_callable(spec: str, root: Path) -> Callable[..., Any]:
    if ":" not in spec:
        raise UsageError(f"expected module:function, got {spec!r}")
    module_name, func_name = spec.split(":", 1)
    for extra in (root, root / "src"):
        if str(extra) not in sys.path:
            sys.path.insert(0, str(extra))
    module = importlib.import_module(module_name)
    func = getattr(module, func_name, None)
    if not callable(func):
        raise UsageError(f"{spec} is not callable")
    return func


def load_scenarios(root: Path, wanted: Sequence[str]) -> list[dict[str, Any]]:
    import jsonschema

    validator = jsonschema.Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8")))
    scenarios: list[dict[str, Any]] = []
    errors: list[str] = []
    for path in sorted((root / "evals/scenarios").glob("*.toml")):
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        for error in validator.iter_errors(data):
            errors.append(
                f"{path.name}: {'/'.join(map(str, error.absolute_path)) or '<root>'}: {error.message}"
            )
        data["_file"] = path.name
        scenarios.append(data)
    ids = [s.get("id") for s in scenarios]
    duplicates = sorted({str(i) for i in ids if ids.count(i) > 1})
    if duplicates:
        errors.append(f"duplicate scenario ids: {', '.join(map(str, duplicates))}")
    if errors:
        raise UsageError("invalid scenarios:\n  " + "\n  ".join(errors))
    if wanted:
        missing = [w for w in wanted if w not in ids]
        if missing:
            raise UsageError(f"unknown scenario(s): {', '.join(missing)}")
        scenarios = [s for s in scenarios if s["id"] in wanted]
    return scenarios


_MISSING = object()


def _json_at(output: str, path: str) -> Any:
    """The value at a dotted `path` in the JSON `output` (list items by index), or _MISSING."""
    try:
        node: Any = json.loads(output)
    except json.JSONDecodeError:
        return _MISSING
    for part in path.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdecimal() and int(part) < len(node):
            node = node[int(part)]
        else:
            return _MISSING
    return node


def _sentences(text: str) -> int:
    return len([s for s in re.split(r"(?<=[.!?…])\s+", text.strip()) if s.strip()])


def _same(left: Any, right: Any) -> bool:
    """JSON equality without Python's bool and number coercion (true != 1, 1 == 1.0)."""
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return left == right
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_same(left[k], right[k]) for k in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(map(_same, left, right))
    return type(left) is type(right) and left == right


def grade_json(check: dict[str, Any], output: str) -> tuple[bool, str]:
    """json_eq, json_list_has and json_list_len: checks on a value inside JSON output."""
    kind = str(check["type"])
    path = str(check["path"])
    found = _json_at(output, path)
    if found is _MISSING:
        return False, f"{kind}: no value at {path!r} (or output is not JSON)"
    if kind == "json_eq":
        return _same(found, check["value"]), f"{path} == {check['value']!r} (got {found!r})"
    if not isinstance(found, list):
        return False, f"{kind}: {path!r} is not a list"
    if kind == "json_list_has":
        match: dict[str, Any] = check["match"]
        ok = any(
            isinstance(item, dict)
            and all(k in item and _same(item[k], v) for k, v in match.items())
            for item in found
        )
        return ok, f"{path} has an item with {match!r}"
    low, high = check.get("min"), check.get("max")
    ok = (low is None or len(found) >= int(low)) and (high is None or len(found) <= int(high))
    return ok, f"{path} length in [{low}, {high}] (got {len(found)})"


def grade(check: dict[str, Any], output: str) -> tuple[bool, str]:
    kind = str(check["type"])
    if kind in ("json_eq", "json_list_has", "json_list_len"):
        return grade_json(check, output)
    if kind == "no_dashes":
        ok = "\u2013" not in output and "\u2014" not in output
        return ok, "no long dashes (U+2013, U+2014)"
    value: Any = check["value"]
    if kind == "max_sentences":
        count = _sentences(output)
        return count <= int(value), f"at most {value} sentences (got {count})"
    flags = re.IGNORECASE if check.get("ignore_case") else 0
    if kind == "contains":
        ok = (str(value).lower() in output.lower()) if flags else (str(value) in output)
        return ok, f"contains {value!r}"
    if kind == "not_contains":
        ok = (str(value).lower() not in output.lower()) if flags else (str(value) not in output)
        return ok, f"does not contain {value!r}"
    if kind == "regex":
        return re.search(str(value), output, flags) is not None, f"matches /{value}/"
    if kind == "max_chars":
        return len(output) <= int(value), f"at most {value} characters (got {len(output)})"
    if kind == "json_schema":
        import jsonschema

        try:
            jsonschema.validate(json.loads(output), value)
        except (json.JSONDecodeError, jsonschema.ValidationError) as exc:
            return False, f"json_schema: {str(exc).splitlines()[0]}"
        return True, "json_schema"
    raise UsageError(f"unknown check type {kind}")


def judge_score(
    judge: Judge, template: str, rubric: str, scenario: dict[str, Any], output: str
) -> tuple[float, str]:
    prompt = string.Template(template).safe_substitute(
        rubric=rubric,
        input=json.dumps(scenario.get("input", {}), ensure_ascii=False),
        output=output,
    )
    reply = judge(prompt)
    match = re.search(r"\{.*\}", reply, re.S)
    data = json.loads(match.group(0)) if match else {}
    score = float(data.get("score", 0.0))
    return max(0.0, min(1.0, score)), str(data.get("reason", ""))


def run_scenarios(
    root: Path,
    scenarios: list[dict[str, Any]],
    target: Target,
    mode: str,
    k_override: int | None,
    judge: Judge | None,
) -> list[ScenarioResult]:
    template = (
        (root / "evals/judge.md").read_text(encoding="utf-8")
        if (root / "evals/judge.md").exists()
        else ""
    )
    results: list[ScenarioResult] = []
    for scenario in scenarios:
        k = k_override or int(scenario.get("k", 1))
        result = ScenarioResult(scenario["id"], k)
        for index in range(k):
            context = {"mode": mode, "run": index, "fixtures_dir": str(root / "evals/fixtures")}
            try:
                output = str(
                    target({k2: v for k2, v in scenario.items() if not k2.startswith("_")}, context)
                )
            except Exception as exc:  # a crashing target is a failed run, not a crashed runner
                result.runs.append(
                    RunResult(
                        scenario["id"], index, False, [], None, "", f"{type(exc).__name__}: {exc}"
                    )
                )
                continue
            checks = [
                {"check": label, "passed": ok}
                for ok, label in (grade(c, output) for c in scenario["checks"])
            ]
            passed = all(c["passed"] for c in checks)
            judged: dict[str, Any] | None = None
            if "judge" in scenario:
                if mode == "online" and judge is not None:
                    score, reason = judge_score(
                        judge, template, scenario["judge"]["rubric"], scenario, output
                    )
                    minimum = float(scenario["judge"].get("min_score", 0.7))
                    judged = {
                        "score": score,
                        "min_score": minimum,
                        "reason": reason,
                        "passed": score >= minimum,
                    }
                    passed = passed and score >= minimum
                else:
                    judged = {"skipped": True}
            result.runs.append(
                RunResult(scenario["id"], index, passed, checks, judged, output[:2000])
            )
        results.append(result)
    return results


def aggregate(results: list[ScenarioResult]) -> dict[str, Any]:
    count = len(results)
    return {
        "scenarios": count,
        "pass_pow_k": round(sum(r.pass_pow_k for r in results) / count, 4) if count else 1.0,
        "pass_at_k": round(sum(r.pass_at_k for r in results) / count, 4) if count else 1.0,
        "runs": sum(len(r.runs) for r in results),
        "passed_runs": sum(r.passes for r in results),
    }


def compare(
    results: list[ScenarioResult],
    summary: dict[str, Any],
    baseline: dict[str, Any] | None,
    threshold: float,
) -> list[str]:
    if not baseline:
        return []
    regressions: list[str] = []
    base_agg = baseline.get("aggregate", {})
    if (
        "pass_pow_k" in base_agg
        and summary["pass_pow_k"] < float(base_agg["pass_pow_k"]) - threshold
    ):
        regressions.append(
            f"aggregate pass^k {summary['pass_pow_k']} < baseline {base_agg['pass_pow_k']} - {threshold}"
        )
    base_scenarios = baseline.get("scenarios", {})
    for result in results:
        before = base_scenarios.get(result.id)
        if (
            before is not None
            and result.pass_pow_k < float(before.get("pass_pow_k", 0.0)) - threshold
        ):
            regressions.append(
                f"{result.id}: pass^k {result.pass_pow_k} < baseline {before['pass_pow_k']}"
            )
    return regressions


def write_results(
    root: Path, mode: str, results: list[ScenarioResult], summary: dict[str, Any]
) -> Path:
    folder = root / "evals/results"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S%fZ")
    path = folder / f"{stamp}-{mode}.jsonl"
    with path.open("w", encoding="utf-8") as handle:
        for result in results:
            for run in result.runs:
                handle.write(
                    json.dumps({"type": "run", "mode": mode, **run.__dict__}, ensure_ascii=False)
                    + "\n"
                )
            handle.write(
                json.dumps(
                    {
                        "type": "scenario",
                        "mode": mode,
                        "id": result.id,
                        "k": result.k,
                        "pass_pow_k": result.pass_pow_k,
                        "pass_at_k": result.pass_at_k,
                        "passes": result.passes,
                    }
                )
                + "\n"
            )
        handle.write(json.dumps({"type": "summary", "mode": mode, **summary}) + "\n")
    return path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="run_evals.py", description="Run eval scenarios and compare with the baseline."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--offline", action="store_true", help="scripted model only, never a real LLM"
    )
    mode.add_argument(
        "--online", action="store_true", help="real model and optional LLM judge (owner action)"
    )
    parser.add_argument("--scenario", action="append", default=[])
    parser.add_argument("--k", type=int)
    parser.add_argument("--target")
    parser.add_argument("--judge")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--threshold", type=float)
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument("--no-results", action="store_true", help="do not write evals/results/")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--root", type=Path, default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        return run(args)
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def run(args: argparse.Namespace) -> int:
    root = (args.root or Path(os.environ.get("HARNESS_ROOT") or Path.cwd())).resolve()
    cfg = load_config(root)
    mode = "online" if args.online else "offline"
    scenarios = load_scenarios(root, args.scenario)
    if not scenarios:
        print("evals: no scenarios")
        return 0
    target_spec = args.target or cfg.get("target") or ""
    if not target_spec:
        raise UsageError("no eval target: set [tool.harness.evals] target = 'module:function'")
    target = load_callable(target_spec, root)
    judge_spec = args.judge or cfg.get("judge") or ""
    judge = load_callable(judge_spec, root) if (mode == "online" and judge_spec) else None
    threshold = (
        args.threshold
        if args.threshold is not None
        else float(cfg.get("threshold", DEFAULT_THRESHOLD))
    )
    results = run_scenarios(root, scenarios, target, mode, args.k, judge)
    summary = aggregate(results)
    baseline_path = args.baseline or (root / "evals/baseline.json")
    baseline_doc = (
        json.loads(baseline_path.read_text(encoding="utf-8"))
        if baseline_path.exists()
        else {"version": 1, "modes": {}}
    )
    full_run = not args.scenario
    regressions = compare(results, summary, baseline_doc.get("modes", {}).get(mode), threshold)
    results_file = None if args.no_results else write_results(root, mode, results, summary)
    if args.update_baseline:
        if os.environ.get("HARNESS_ROLE") != "owner":
            raise UsageError("--update-baseline is owner only (HARNESS_ROLE=owner)")
        if not full_run:
            raise UsageError("--update-baseline needs a full run (no --scenario)")
        baseline_doc.setdefault("modes", {})[mode] = {
            "recorded_at": dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat(),
            "aggregate": summary,
            "scenarios": {
                r.id: {"pass_pow_k": r.pass_pow_k, "pass_at_k": r.pass_at_k, "k": r.k}
                for r in results
            },
        }
        baseline_path.write_text(json.dumps(baseline_doc, indent=2) + "\n", encoding="utf-8")
    has_baseline = bool(baseline_doc.get("modes", {}).get(mode))
    failed = [r.id for r in results if r.pass_pow_k < 1.0]
    ok = not regressions and (has_baseline or not failed or args.update_baseline)
    if args.json:
        print(
            json.dumps(
                {
                    "mode": mode,
                    "ok": ok,
                    "summary": summary,
                    "regressions": regressions,
                    "scenarios": {
                        r.id: {
                            "pass_pow_k": r.pass_pow_k,
                            "pass_at_k": r.pass_at_k,
                            "passes": r.passes,
                            "k": r.k,
                        }
                        for r in results
                    },
                    "results_file": str(results_file) if results_file else None,
                },
                indent=2,
            )
        )
    else:
        for r in results:
            print(
                f"{'PASS' if r.pass_pow_k == 1.0 else 'FAIL'} {r.id:<32} {r.passes}/{len(r.runs)} runs  pass^k {r.pass_pow_k:.0f}  pass@k {r.pass_at_k:.0f}"
            )
        print(
            f"evals ({mode}): pass^k {summary['pass_pow_k']}, pass@k {summary['pass_at_k']} over {summary['scenarios']} scenario(s)"
        )
        for regression in regressions:
            print(f"regression: {regression}")
        if not has_baseline and failed:
            print(f"no {mode} baseline yet and {len(failed)} scenario(s) fail: {', '.join(failed)}")
        if results_file:
            print(f"results: {results_file.relative_to(root)}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
