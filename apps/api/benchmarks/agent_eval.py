"""Versioned offline evaluation. Loaded explicitly as a pytest plugin by scripts/agent-eval.sh."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import platform
import re
import subprocess
import unicodedata

import pytest

API = Path(__file__).resolve().parents[1]
BASE = API / "evals/agent-v1"
VERSION = "agent-v1"
EXPECTED = {"regression": {"routing": 200, "coding": 50, "collaboration": 30, "recovery": 30},
            "reserve": {"routing": 30}}


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def prompts(split):
    return read(BASE / ("reserve.json" if split == "reserve" else "routing.json"))


def validate(catalog):
    identities, nodes, texts = set(), set(), set()
    for split, counts in EXPECTED.items():
        rows = catalog[split]
        if Counter(r["suite"] for r in rows) != counts:
            raise ValueError(f"Incomplete {split} suite")
        for r in rows:
            key, node = r["id"], r["node"]
            if not re.fullmatch(r"[a-z0-9_-]+", key) or key in identities or node in nodes:
                raise ValueError(f"Duplicate or invalid case {key}")
            identities.add(key)
            nodes.add(node)
            if not re.fullmatch(r"tests/test_[a-z0-9_]+\.py::test_[a-z0-9_]+(?:\[[a-z0-9_-]+\])?", node):
                raise ValueError(f"Invalid test selector {key}")
            if "_live.py" in node or not r["category"]:
                raise ValueError(f"Invalid offline test {key}")
            if r["suite"] != "routing":
                continue
            normalized = unicodedata.normalize("NFKC", r["content"]).casefold()
            normalized = re.sub(r"[\s。！？!?,，.]+", "", normalized)
            if not normalized or normalized in texts:
                raise ValueError(f"Overlapping prompt {key}")
            texts.add(normalized)
            expected = r["expected"]
            if r["kind"] == "schedule":
                if expected.get("mode") not in {"single", "parallel", "dynamic", "review", "serial", "blocked"}:
                    raise ValueError(f"Invalid schedule {key}")
            elif r["kind"] != "intent" or not expected.get("requestType") or not expected.get("route"):
                raise ValueError(f"Incomplete intent {key}")


def load_catalog(*, pinned=True):
    original = read(BASE.parent / "intent_cases.json")["cases"]
    catalog = {"regression": [
        dict(row, suite="routing", kind="intent",
             node=f"tests/test_intent_recognition.py::test_labeled_intent_case[{row['id']}]")
        for row in original], "reserve": []}
    for split in catalog:
        catalog[split].extend(dict(row, suite="routing",
                                   node=f"tests/test_agent_eval_prompts.py::test_routing[{row['id']}]")
                              for row in prompts(split))
    catalog["regression"].extend(read(BASE / "contracts.json"))
    validate(catalog)
    digest = sha256(json.dumps(catalog, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if pinned and read(BASE / "manifest.json") != dict(version=VERSION, counts=EXPECTED, sha256=digest):
        raise ValueError("Dataset changed. Review the diff and explicitly version the catalog.")
    return catalog, digest


def score(items, records):
    results = []
    for case in items:
        events = records.get(case["node"], [])
        outcomes = [status for _, status, _ in events]
        if not events:
            status = "missing"
        elif "failed" in outcomes:
            status = "failed"
        elif "skipped" in outcomes:
            status = "skipped"
        elif [stage for stage, _, _ in events] != ["setup", "call", "teardown"] or outcomes != ["passed"] * 3:
            status = "invalid"
        else:
            status = "passed"
        results.append({**{k: case[k] for k in ("id", "category", "node", "suite")},
                        "status": status, "elapsedMs": round(sum(e[2] for e in events) * 1000, 3)})
    return results


def compare(baseline, current, max_increase):
    for key in ("schema", "dataset", "split", "digest", "environment"):
        if baseline[key] != current[key]:
            raise ValueError(f"Incompatible baseline: {key}")
    old = {r["id"]: r for r in baseline["cases"]}
    new = {r["id"]: r for r in current["cases"]}
    if not old or old.keys() != new.keys() or len(old) != len(baseline["cases"]) or len(new) != len(current["cases"]):
        raise ValueError("Missing or repeated baseline IDs")
    for row in (*old.values(), *new.values()):
        if not math.isfinite(row["elapsedMs"]) or row["elapsedMs"] < 0:
            raise ValueError("Invalid duration")
    before = sum(r["elapsedMs"] for r in old.values())
    after = sum(r["elapsedMs"] for r in new.values())
    if max_increase is not None and (before <= 0 or max_increase < 0 or not math.isfinite(max_increase)):
        raise ValueError("Invalid time budget or baseline")
    delta = 100 * (after - before) / before if before else None
    return dict(regressions=[key for key in old if old[key]["status"] == "passed" and new[key]["status"] != "passed"],
                elapsedChangePct=round(delta, 2) if delta is not None else None,
                maxIncreasePct=max_increase, exceeded=max_increase is not None and delta > max_increase)


def pytest_addoption(parser):
    parser.addoption("--eval-observe", action="store_true")
    parser.addoption("--agent-eval-split", choices=list(EXPECTED), default="regression")
    parser.addoption("--eval-baseline", type=Path)
    parser.addoption("--max-increase-pct", type=float)


def pytest_configure(config):
    try:
        catalog, digest = load_catalog()
        split = config.option.agent_eval_split
        baseline = config.option.eval_baseline
        if not baseline and config.option.max_increase_pct is not None:
            raise ValueError("A time gate requires --eval-baseline")
        gate = Gate(split, digest, catalog[split], read(baseline) if baseline else None)
    except (ValueError, KeyError, OSError, TypeError) as exc:
        raise pytest.UsageError(str(exc)) from exc
    if config.option.eval_observe and split != "regression":
        raise pytest.UsageError("Reserve is excluded from ordinary CI")
    if not config.option.eval_observe:
        config.args = list(gate.nodes)
    config.pluginmanager.register(gate, "agent-eval-results")


def check_selection(expected, actual, observe):
    counts = Counter(actual)
    if any(counts[node] != 1 for node in expected) or (not observe and len(actual) != len(expected)):
        raise pytest.UsageError("Collected nodes differ from the frozen split")


class Gate:
    def __init__(self, split, digest, items, baseline):
        self.split, self.digest, self.items, self.baseline = split, digest, items, baseline
        self.records = defaultdict(list)
        self.nodes = dict.fromkeys(row["node"] for row in items)

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, config, items):
        check_selection(self.nodes, [item.nodeid for item in items], config.option.eval_observe)

    def pytest_runtest_logreport(self, report):
        if report.nodeid in self.nodes:
            self.records[report.nodeid].append((report.when, report.outcome, report.duration))

    def pytest_sessionfinish(self, session, exitstatus):
        config = session.config
        rows = score(self.items, self.records)
        results = {}
        for group, total in EXPECTED[self.split].items():
            subset = [r for r in rows if r["suite"] == group]
            results[group] = dict(total=total, passed=sum(r["status"] == "passed" for r in subset),
                                  elapsedMs=round(sum(r["elapsedMs"] for r in subset), 3))
        revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=API, capture_output=True, text=True)
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=API, capture_output=True)
        files = sorted({r["node"].split("::")[0] for r in self.items})
        policy = sha256()
        for file in files:
            policy.update(file.encode() + b"\0" + (API / file).read_text(encoding="utf-8").encode())
        environment = dict(system=platform.system(), architecture=platform.machine(), python=platform.python_version(),
                           pytest=pytest.__version__, browser=os.getenv("AGENTHUB_VALIDATION_BROWSER_CHANNEL", "default"),
                           policy=policy.hexdigest())
        report = dict(schema=1, dataset=VERSION, split=self.split, digest=self.digest,
                      environment=environment, createdAt=datetime.now(timezone.utc).isoformat(),
                      revision=revision.stdout.strip() or None, dirty=bool(dirty.stdout) if not dirty.returncode else None,
                      source="offline", tokens=None, suites=results, cases=rows)
        failures = [r for r in rows if r["status"] != "passed"]
        errors = []
        if self.baseline is not None:
            try:
                diff = compare(self.baseline, report, config.option.max_increase_pct)
                report["comparison"] = diff
                if diff["exceeded"]:
                    errors.append("超过指定耗时预算")
            except (ValueError, TypeError, KeyError) as exc:
                errors.append(str(exc))
        if exitstatus:
            errors.append(f"pytest exit {int(exitstatus)}")
        report["errors"] = errors
        report["passed"] = not failures and not errors
        if not report["passed"] and not exitstatus:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
        output = Path(config.option.basetemp).parent
        with (output / "agent-eval.json").open("x", encoding="utf8") as stream:
            json.dump(report, stream, indent=2, ensure_ascii=False)
        lines = [f"## Agent Eval · {VERSION} · {self.split}", "",
                 f"离线通过 {len(rows)-len(failures)}/{len(rows)}，未测真实模型 Token。", "",
                 "| 分组 | 通过 | 用例合计耗时（秒） |", "| --- | ---: | ---: |"]
        for name, values in results.items():
            lines.append(f"| {name} | {values['passed']}/{values['total']} | {values['elapsedMs']/1000:.3f} |")
        if "comparison" in report:
            lines.extend(["", f"相对基线耗时变化 {report['comparison']['elapsedChangePct']}%"])
        lines.extend(["", *errors, *[f"- {r['id']} · {r['status']} · {r['node']}" for r in failures]])
        with (output / "agent-eval.md").open("x", encoding="utf8") as stream:
            stream.write("\n".join(lines) + "\n")
        terminal = config.pluginmanager.get_plugin("terminalreporter")
        if terminal:
            terminal.write_line(f"Agent Eval {self.split}: {len(rows)-len(failures)}/{len(rows)} · {output}")
            for error in errors:
                terminal.write_line(error)


def native_metrics(data):
    """Reject incomplete usage or a different trial before comparing aggregate costs."""
    from benchmarks.verify_adaptive import verify

    verify(data)
    rows = data["rows"]
    if any(r["source"] != "native" or r["tokens"] is None or not r["passed"]
           or type(r["elapsedMs"]) is not int or r["elapsedMs"] <= 0 for r in rows):
        raise ValueError("Native comparison requires six complete successful pairs with reported usage")
    if any(Counter(r["providers"]) != Counter(c["adapter"] for c in receipt["receipts"])
           for r, receipt in zip(rows, data["receipts"], strict=True)):
        raise ValueError("Incomplete native receipts")
    result = {}
    for mode in ("single", "serial", "adaptive"):
        group = [r for r in rows if r["mode"] == mode]
        result[mode] = dict(calls=sum(r["attempts"] for r in group),
                            elapsedMs=sum(r["elapsedMs"] for r in group),
                            tokens=sum(r["tokens"] for r in group))
    return result


def native_gate(baseline, current, time_pct, token_pct):
    violations, changes = [], {}
    for mode, values in baseline.items():
        for metric, limit in (("elapsedMs", time_pct), ("tokens", token_pct)):
            if not math.isfinite(limit) or limit < 0 or values[metric] <= 0:
                raise ValueError("Invalid native baseline or budget")
            key = f"{mode}.{metric}"
            delta = 100 * (current[mode][metric] - values[metric]) / values[metric]
            changes[key] = round(delta, 2)
            if delta > limit:
                violations.append(key)
    return dict(passed=not violations, changesPct=changes, violations=violations)


def evidence(candidate=None, time_pct=None, token_pct=None):
    from benchmarks.verify_delivery import verify_snapshot

    path = API.parents[1] / "openspec/changes/agenthub-workflow-evaluation"
    first = verify_snapshot(read(path / "paired-measurements.json"))
    baseline = read(path / "adaptive-native.json")
    metrics = native_metrics(baseline)
    summary = dict(source="archived-native", pairedCalls=first["reportedCalls"], pairedTokens=first["knownTokens"],
                   adaptiveTrial=metrics, prelaunchFailures=len(baseline["prelaunchFailures"]),
                   interruptedBeforeLaunch=len(baseline["interruptedBeforeLaunch"]))
    if candidate:
        other = read(Path(candidate))
        for key in ("test_adaptive_comparison.py", "delivery_comparison.py"):
            if baseline["sourceDigests"][key] != other["sourceDigests"][key]:
                raise ValueError("Trial contract changed")
        if baseline["rows"][0]["tree"] != other["rows"][0]["tree"]:
            raise ValueError("Initial tree changed")
        summary["gate"] = native_gate(metrics, native_metrics(other), float(time_pct), float(token_pct))
    return summary


if __name__ == "__main__":
    import sys
    try:
        summary = evidence(*sys.argv[1:])
    except (ValueError, KeyError, OSError, IndexError, TypeError, AssertionError) as exc:
        print(f"Invalid Agent Eval evidence: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    print(json.dumps(summary, indent=2))
    raise SystemExit(0 if summary.get("gate", {}).get("passed", True) else 1)
