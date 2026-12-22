"""Opt-in Node and Python tests. Only synthetic projects, no model calls."""
import json
import os

import pytest

from app import room_project_tests, room_test_sandbox
from test_group_auto_execution import runtime
from test_room_coding import accept, git, project_room, run, simulate, submit

pytestmark = pytest.mark.skipif(
    os.getenv("AGENTHUB_TEST_PROJECT_DOCKER") != "1",
    reason="Requires explicit opt-in to run project tests in prepared local Docker images",
)

NODE = """
import test from "node:test"
import assert from "node:assert/strict"
import fs from "node:fs"
import {reached} from "./limit.mjs"
test("threshold", () => assert.equal(reached(18), true))
test("isolated", () => {
  assert.equal(process.getuid(), 10002)
  assert.deepEqual(fs.readdirSync("/sys/class/net"), ["lo"])
  assert.ok(!fs.existsSync("/var/run/docker.sock") && !fs.existsSync("/work/.git"))
  assert.ok(!Object.keys(process.env).some(k => k.startsWith("AGENTHUB_")))
  for (const path of ["src/limit.mjs", "src/limit.test.mjs", "src/new", "/work/new", "/tmp/new"]) {
    assert.throws(() => fs.writeFileSync(path, "overwrite"), (e) => ["EACCES","EROFS"].includes(e.code))
  }
  console.log("private node output")
})
"""

PYTHON = """
import os, unittest
from pathlib import Path
from limit import reached
class TestLimit(unittest.TestCase):
    def test_threshold(self):
        self.assertTrue(reached(18))
    def test_isolated(self):
        self.assertEqual(os.getuid(), 10002)
        self.assertEqual(os.listdir("/sys/class/net"), ["lo"])
        self.assertFalse(Path("/var/run/docker.sock").exists() or Path("/work/.git").exists())
        self.assertFalse(any(k.startswith("AGENTHUB_") for k in os.environ))
        for name in ["src/limit.py", "src/test_limit.py", "src/new", "/work/new", "/tmp/new"]:
            with self.assertRaises(OSError) as error:
                Path(name).write_text("overwrite")
            self.assertIn(error.exception.errno, [13, 30])
        print("private python output")
"""


@pytest.mark.parametrize("kind, source, test, code, body", [
    ("frontend", "src/limit.mjs", "src/limit.test.mjs", "export const reached = x => x > 18", NODE),
    ("backend", "src/limit.py", "src/test_limit.py", "def reached(x): return x > 18", PYTHON),
], ids=["node", "python"])
def test_live_isolated_suite_pass_fail_and_no_tests(kind, source, test, code, body):
    base = {source: code, test: body}
    changes = {source: code.replace(">", ">=") if kind == "backend" else code.replace("x >", "x >=")}
    worker, review = room_project_tests.prepare(kind, base, [(["one"], changes), (["two"], {source: code})])
    assert review["tests"] == [test]
    for index, status in enumerate(["passed", "failed"]):
        report = {"checks": [dict(kind="compile", status="passed")]}
        room_project_tests.attach(report, worker, review, index, {**base, **changes} if index == 0 else base)
        receipt = report["projectTests"]
        assert receipt["status"] == report["status"] == status, receipt
        assert receipt["total"] == 2 and receipt["passed"] == 2 - index
        assert receipt["cleaned"] and "private" not in str(report)
    empty = worker.execute({test: ""}, [test])
    assert empty["cleaned"] and empty["status"] != "passed"


def test_live_project_timeout_is_not_a_pass_and_reclaims_the_worker():
    worker = room_test_sandbox.connect("backend")
    path = "src/test_wait.py"
    result = worker.execute({path: "import time; time.sleep(35)"}, [path])
    assert result["status"] == "skipped" and result["reason"] == "timeout" and result["cleaned"]


@pytest.mark.parametrize("kind, first, second, good, skipped", [
    ("frontend", "src/a.test.mjs", "src/b.spec.mjs",
     'import test from "node:test"; test("one", () => {});',
     'import test from "node:test"; test.skip("two", () => {});'),
    ("backend", "src/test_a.py", "src/b_test.py",
     "import unittest\nclass Suite(unittest.TestCase):\n def test_one(self): pass",
     "import unittest\nclass Other(unittest.TestCase):\n @unittest.skip('skip')\n def test_two(self): pass"),
], ids=["node", "python"])
def test_live_multiple_files_with_skips_or_a_silent_module_are_incomplete(kind, first, second, good, skipped):
    worker = room_test_sandbox.connect(kind)
    result = worker.execute({first: good, second: skipped}, [first, second])
    assert result["status"] == "skipped" and result["cleaned"]
    assert result["passed"] == result["skipped"] == 1 and result["total"] == 2
    result = worker.execute({first: good, second: ""}, [first, second])
    assert result["status"] == "skipped" and result["cleaned"] and result["reason"] == "incomplete"


def test_live_python_http_confirmation_and_receipt(runtime, tmp_path, monkeypatch):
    files = {"query.py": "def query(s): return s\n", "results.py": "def accepts(a, b): return True\n",
             "test_search.py": """
import unittest
from query import query
from results import accepts
class TestSearch(unittest.TestCase):
    def test_trim(self): self.assertEqual(query(" a b "), "a b")
    def test_stale(self): self.assertFalse(accepts(1, 2))
    def test_fresh(self): self.assertTrue(accepts(2, 2))
"""}
    db, http, url, data, root, source = project_room(runtime, tmp_path, monkeypatch, role="backend", files=files)
    simulate(monkeypatch, mode="backend", barrier=False)
    batch = submit(http, url, data)
    run(db)
    view = http.get(batch).json()
    assert view["projectTestsEnabled"] and view["state"] == "ready"
    request = dict(runIds=[c["runId"] for c in view["candidates"]])
    url = batch + "/project-tests"
    preview = http.post(url, json=request).json()
    assert preview["runner"] == "Python · unittest" and preview["tests"] == ["src/test_search.py"]
    result = http.post(url, json=dict(**request, confirm=True, ticket=preview["ticket"]))
    assert result.is_success, result.status_code
    report = result.json()
    assert report["recommendation"] is None and report == http.get(batch).json()["evaluation"]
    candidate, = report["results"]
    assert candidate["status"] == "partial"  # No Python type checker configured.
    evidence = candidate["projectTests"]
    assert evidence["status"] == "passed" and evidence["passed"] == evidence["total"] == 3
    assert evidence["testDigest"] == preview["testDigest"] and evidence["cleaned"]
    assert not git(root, "status", "--porcelain") and not git(source, "status", "--porcelain")


def test_live_large_split_from_import_to_manual_delivery(runtime, tmp_path, monkeypatch):
    """Distinct blobs near the byte limit exercise real Git indexing and tar streaming."""
    cases = [
        dict(path="src/query.ts", function="query", kind=kind, args=[value], expected=value.strip())
        for kind, value in [("behavior", "  hello "), ("regression", "hi   there ")]
    ] + [
        dict(path="src/results.ts", function="accepts", kind=kind, args=[n, 3], expected=n == 3)
        for kind, n in [("behavior", 2), ("regression", 3)]
    ]
    files = {f"extra{i}.ts": f"export const val{i} = {i}\n//" + str(i).zfill(5)*1560 + "\n" for i in range(2043)}
    files.update({
        "query.ts": "export const query = (s: string) => s\n",
        "results.ts": "export const accepts = (a: number,b: number) => true\n",
        "consumer.ts": ('import {query} from "./query"; import {accepts} from "./results"; '
                        'export const ok: boolean = accepts(query(" s ").length,1)\n'),
        "agenthub.tests.json": json.dumps(dict(version=1, cases=cases)),
        "search.test.mjs": """
import test from "node:test"
import assert from "node:assert/strict"
import {query} from "./query.ts"
import {accepts} from "./results.ts"
test("search", () => assert.equal(query(" a b "), "a b"))
test("stale", () => assert.equal(accepts(1,2),false))
test("current", () => assert.equal(accepts(2,2),true))
""",
    })
    db, http, url, data, root, source = project_room(runtime, tmp_path, monkeypatch, files=files)
    assert not (root / "src/omitted.ts").exists()
    inventory = http.post(url.split("/bot-rooms")[0] + "/files", json={})
    assert inventory.is_success and len(inventory.json()["files"]) == 2048
    calls = simulate(monkeypatch, barrier=False)
    batch = submit(http, url, data)
    runs = run(db)
    assert len(calls) == len({cwd for _, cwd, _ in calls}) == 2
    assert all(r.state == "completed" for r in runs), [r.error_code for r in runs]
    view = http.get(batch).json()
    assert view["state"] == "ready"
    ids = [c["runId"] for c in view["candidates"]]
    static, = http.post(batch + "/evaluate", json=dict(runIds=ids, profile="project")).json()["results"]
    scope, = static["scopes"]
    assert scope["totalFiles"] == 2047 and scope["affectedFiles"] == 4
    assert scope["files"] == ["src/consumer.ts", "src/query.ts", "src/results.ts", "src/search.test.mjs"]
    assert scope["partialTypeFiles"] == ["src/consumer.ts", "src/query.ts", "src/results.ts"]
    assert static["status"] == "partial"  # No node:test declarations in this baseline.
    assert {c["kind"]: c["passed"] for c in static["checks"] if "passed" in c} == {"behavior": 2, "regression": 2}

    endpoint = batch + "/project-tests"
    review = http.post(endpoint, json=dict(runIds=ids)).json()
    assert review["fileCount"] == 2048 and review["tests"] == ["src/search.test.mjs"]
    assert 15 * 1024**2 < review["inputs"][0]["bytes"] <= 16 * 1024**2
    result = http.post(endpoint, json=dict(runIds=ids, ticket=review["ticket"], confirm=True))
    assert result.is_success, result.status_code
    report = result.json()
    assert report["recommendation"] is None
    candidate, = report["results"]
    assert candidate["status"] == "partial"
    evidence = candidate["projectTests"]
    assert evidence["cleaned"] and evidence["passed"] == evidence["total"] == 3
    assert evidence["snapshotDigest"] == review["inputs"][0]["snapshotDigest"]
    assert evidence["testDigest"] == review["testDigest"] and evidence["status"] == "passed"
    assert not git(root, "status", "--porcelain") and not git(source, "status", "--porcelain")
    accept(http, batch, ids)
    assert sorted(git(root, "diff", "--name-only").splitlines()) == ["src/query.ts", "src/results.ts"]
    assert not git(root, "diff", "--cached", "--name-only") and not git(source, "status", "--porcelain")
    delivered = http.get(batch).json()
    assert delivered["receipt"] and delivered["evaluation"] == report
