"""Large managed snapshots exercise real parsers and the normal candidate API."""

import pytest

from app import room_checks
from test_group_auto_execution import runtime
from test_room_coding import git, project_room, run, simulate, submit


def check(base, changes, profile="source"):
    report = room_checks.check_snapshot(base, changes, profile)
    return report, {row["kind"]: row for row in report["checks"]}


def unrelated(extension="ts", count=80):
    return {f"alpha/unrelated{i}.{extension}": "// unused\n" if extension == "ts" else "# unused\n"
            for i in range(count)}


def test_changed_leaf_reexports_consumers_and_their_imports_without_unrelated_diagnostics():
    base = {
        **unrelated(),
        "alpha/broken.ts": "export const =",
        "src/z.ts": "export const answer = 42",
        "src/api/index.ts": 'export {answer} from "../z.js"',
        "src/view.ts": 'import {answer} from "./api"; import {show} from "./show"; show(answer)',
        "src/show.ts": "export function show(value: number) {}",
        "src/unused.ts": 'import {show} from "./show"; show("not a number")',
    }
    changes = {"src/z.ts": 'export const answer = "42"'}
    report, checks = check(base, changes)
    assert checks["compile"]["status"] == "passed"
    assert checks["types"]["status"] == report["status"] == "failed"
    assert checks["types"]["files"] == ["src/view.ts"]
    scope = report["scopes"][0]
    assert scope["mode"] == "incremental" and scope["totalFiles"] == len(base)
    assert scope["files"] == ["src/api/index.ts", "src/show.ts", "src/view.ts", "src/z.ts"]
    assert scope["affectedFiles"] == 4 and not scope["limitations"]
    assert scope == check(dict(reversed(base.items())), changes)[0]["scopes"][0]


def test_byte_limit_and_profile_contract_roots_even_when_disconnected():
    base = {
        "alpha/large.ts": "//" + "测" * 100000,
        "alpha/more.ts": "//" + "测" * 90000,
        "src/query.ts": "export const query = (s: string) => s",
        "src/results.ts": "export const accepts = (a: number,b: number) => a === b",
    }
    changes = {"src/query.ts": base["src/query.ts"] + ".trim()"}
    report, checks = check(base, changes, "search")
    assert report["status"] == "passed", checks
    assert report["scopes"][0]["files"] == ["src/query.ts", "src/results.ts"]
    assert report["scopes"][0]["checkedBytes"] == sum(len(v.encode()) for v in
                                                (changes["src/query.ts"], base["src/results.ts"]))


def test_fixed_src_alias_reverse_edges_and_static_commonjs_imports():
    base = {
        **unrelated(),
        "web/src/lib/shared.ts": "export const answer = 2",
        "web/src/app/read.ts": 'import {answer} from "@/lib/shared"; export const n: number = answer',
        "web/src/lib/other.cjs": 'const s = require("./shared"); void s',
        "web/src/lib/lazy.ts": 'export const lazy = () => import("./shared")',
    }
    report, checks = check(base, {"web/src/lib/shared.ts": "export const answer = '2'"})
    assert len(report["scopes"][0]["files"]) == 4
    assert "web/src/app/read.ts" in checks["types"]["files"]
    assert checks["types"]["status"] == "failed"


def test_ambiguous_src_alias_is_not_silently_resolved_to_one_package():
    base = {**unrelated(), "a/src/a.ts": "export const a = 1", "b/src/a.ts": "export const a = 2",
            "src/read.ts": 'import {a} from "@/a"'}
    report, checks = check(base, {"src/read.ts": base["src/read.ts"] + "\n"})
    assert report["scopes"][0]["limitations"]
    assert checks["types"]["status"] == "skipped"


def test_unmapped_reverse_alias_does_not_hide_a_possible_consumer():
    base = {**unrelated(), "src/query.ts": "export const query = (s:string) => s",
            "other/src/query.ts": "export const query = (s:string) => s",
            "src/use.ts": 'import {query} from "@/query"; export const result: number = query("a")'}
    report, checks = check(base, {"src/query.ts": base["src/query.ts"] + ".trim()"}, "query")
    assert report["status"] == "partial" and report["scopes"][0]["limitations"]
    assert checks["types"]["status"] == "skipped"


def test_full_program_with_a_missing_side_effect_import_cannot_win():
    base = {"src/query.ts": "export const query = (s:string) => s", "src/setup.ts": 'import "./missing"'}
    report, checks = check(base, {"src/query.ts": base["src/query.ts"] + ".trim()"}, "query")
    assert report["status"] == "partial"
    assert checks["compile"]["status"] == "passed" and checks["types"]["status"] == "skipped"


def test_external_test_dependency_keeps_provable_consumer_errors_and_never_grants_a_full_pass():
    base = {
        **unrelated(),
        "src/query.ts": "export const query = (s: string) => s",
        "src/render.ts": 'import {query} from "./query"; export const label: string = query("a")',
        "src/search.test.ts": 'import test from "node:test"; import {query} from "./query"; test("q", () => query("a"))',
        "src/suite.ts": 'import "./search.test"; export const ignored: number = "external suite"',
    }
    report, checks = check(base, {"src/query.ts": "export const query = (s: string) => s.length"})
    assert checks["types"]["status"] == report["status"] == "failed"
    assert checks["types"]["files"] == ["src/render.ts"] and "TS2322" in checks["types"]["detail"]
    fixed, checks = check(base, {"src/query.ts": base["src/query.ts"] + ".trim()"}, "query")
    scope, = fixed["scopes"]
    assert scope["affectedFiles"] == len(scope["files"]) == 4
    assert scope["partialTypeFiles"] == ["src/query.ts", "src/render.ts"]
    assert checks["types"]["status"] == "skipped" and "2/4" in checks["types"]["detail"]
    assert fixed["status"] == "partial" and checks["behavior"]["status"] == "passed"


def test_python_package_parents_relative_imports_cycle_and_reverse_tests_are_parsed_only(tmp_path):
    marker = tmp_path / "not-run"
    base = {
        **unrelated("py"),
        "src/pkg/__init__.py": "",
        "src/pkg/leaf.py": "def load(): return 2\n",
        "src/pkg/helper.py": "from . import leaf\n",
        "src/pkg/wrapper.py": "from .leaf import load\n",
        "tests/test_feature.py": f"from pkg.wrapper import load\nopen({str(marker)!r}, 'w')\n",
        "extra/oops.py": "def bad(:",
    }
    change = {"src/pkg/leaf.py": "from . import helper\ndef load(): return 3\n"}
    report, checks = check(base, change)
    assert not marker.exists() and str(marker) not in str(report)
    assert checks["compile"]["status"] == "passed"
    assert checks["types"]["status"] == "skipped"
    assert report["scopes"][0]["files"] == sorted(k for k in base if k.startswith(("src/", "tests/")))
    assert not report["scopes"][0]["limitations"]
    bad, checks = check(base, {"src/pkg/leaf.py": "if :\n"})
    assert bad["status"] == "failed" and checks["compile"]["files"] == ["src/pkg/leaf.py"]


@pytest.mark.parametrize("source", ['import "./absent"', 'const file = "./a"; import(file)'])
def test_unresolved_or_dynamic_local_import_never_counts_as_complete(source):
    base = {**unrelated(), "src/z.ts": "", "src/query.ts": "export const query = (s:string) => s.trim()"}
    report, checks = check(base, {"src/z.ts": source}, "query")
    assert report["status"] == "partial" and report["scopes"][0]["limitations"]
    assert checks["compile"]["status"] == "passed" and checks["types"]["status"] == "skipped"


def test_many_consumers_run_a_joint_check_across_syntax_batches():
    base = {f"a{i}.ts": 'import {query} from "./src/query"' for i in range(100)}
    base["src/query.ts"] = "export const query = (s:string) => s"
    report, checks = check(base, {"src/query.ts": base["src/query.ts"] + ".trim()"}, "query")
    assert checks["compile"]["status"] == "passed"
    assert report["status"] == "passed", report["checks"]
    scope = report["scopes"][0]
    assert "src/query.ts" in scope["files"] and len(scope["files"]) == 101
    assert scope["affectedFiles"] == len(base) and not scope["limitations"]
    assert scope["batches"] == 2 and checks["types"]["status"] == "passed"
    assert "跨批联合" in checks["types"]["detail"] and scope["completedBatches"] == 2
    base["a99.ts"] += '\nexport const result: number = query("a")'
    report, checks = check(base, {"src/query.ts": base["src/query.ts"] + ".trim()"}, "query")
    assert report["status"] == "failed" and checks["types"]["files"] == ["a99.ts"]
    assert "TS2322" in checks["types"]["detail"]
    base["a99.ts"] += "\nexport const ="
    report, checks = check(base, {"src/query.ts": base["src/query.ts"] + ".trim()"}, "query")
    assert report["status"] == "failed" and checks["compile"]["files"] == ["a99.ts"]


def test_missing_joint_type_pass_keeps_compilation_and_never_recommends(monkeypatch):
    base = {f"a{i}.ts": 'import {query} from "./src/query"' for i in range(64)}
    base["src/query.ts"] = "export const query = (s:string) => s"
    original = room_checks._run

    def fail_joint(language, files, before, **kwargs):
        if kwargs.get("types_only"):
            assert len(files) == 65 and not before
            raise OSError("hidden failure")
        return original(language, files, before, **kwargs)

    monkeypatch.setattr(room_checks, "_run", fail_joint)
    report, checks = check(base, {"src/query.ts": base["src/query.ts"] + ".trim()"}, "query")
    assert report["status"] == "partial" and checks["compile"]["status"] == "passed"
    assert checks["types"]["status"] == "skipped" and "hidden failure" not in str(report)
    assert any("联合类型检查未完成" in reason for reason in report["scopes"][0]["limitations"])


@pytest.mark.parametrize("count, size", [(256, 0), (7, 310000)])
def test_joint_type_check_has_its_own_bounded_budget(count, size):
    from app.room_check_scope import select_files

    base = {**{f"a{i}.ts": "//" + "x" * size for i in range(count)}, "z.ts": "export const z = 1"}

    def graph(*args, **kwargs):
        return dict(edges=[[count] for _ in range(count)] + [[]], incomplete=[])

    scope, batches, _ = select_files("js", base, {"z.ts": ""}, {}, graph)
    assert sum(map(len, batches)) == len(base)
    assert any("联合类型检查预算" in text for text in scope["limitations"])


def test_syntax_budget_is_bounded_and_always_keeps_the_changed_root():
    from app.room_check_scope import select_files

    base = {**unrelated(count=1000), "src/z.ts": "export const z = 1"}

    def graph(*args, **kwargs):
        return dict(edges=[[1000] for _ in range(1000)] + [[]], incomplete=[])

    scope, batches, _ = select_files("js", base, {"src/z.ts": ""}, {}, graph)
    assert len(batches) == 8 and all(len(batch) <= 64 for batch in batches)
    assert batches[0][0] == "src/z.ts" and scope["affectedFiles"] == 1001
    assert any("仍有" in text for text in scope["limitations"])


def test_failed_worker_does_not_claim_missing_batch_checked(monkeypatch):
    base = {f"{name}.ts": "//" + "x" * 320000 for name in ("a", "b")}
    actual = room_checks._run

    def interrupted(language, files, before, **kwargs):
        if not kwargs.get("index") and "b.ts" in files:
            raise OSError("private details")
        return actual(language, files, before, **kwargs)

    monkeypatch.setattr(room_checks, "_run", interrupted)
    report, checks = check(base, {k: v + "\n" for k, v in base.items()})
    assert report["status"] == "partial" and report["scopes"][0]["files"] == ["a.ts"]
    assert report["scopes"][0]["completedBatches"] == 1 and report["scopes"][0]["batches"] == 2
    assert checks["compile"]["status"] == "skipped" and "private details" not in str(report)


def test_large_js_unknown_reverse_dynamic_consumers_prevent_recommendation():
    base = {**unrelated(), "src/query.ts": "export const query = (s:string) => s",
            "src/lazy.ts": "export const load = (name:string) => import(name)"}
    report, checks = check(base, {"src/query.ts": base["src/query.ts"] + ".trim()"}, "query")
    assert report["status"] == "partial" and report["scopes"][0]["limitations"]
    assert checks["types"]["status"] == "skipped"


def test_large_changes_are_all_syntax_checked_in_bounded_chunks():
    base = {f"{name}.ts": "//" + "x" * 320000 for name in ("a", "b")}
    changes = {k: v + "\nexport const =" for k, v in base.items()}
    report, checks = check(base, changes)
    assert report["status"] == "failed"
    assert checks["compile"]["files"] == ["a.ts", "b.ts"]
    assert checks["types"]["status"] == "skipped"


def test_unavailable_graph_is_not_a_pass_or_an_excuse_to_skip_changed_file(monkeypatch):
    base = {**unrelated(), "src/query.ts": "export const query = (s:string) => s"}
    actual = room_checks._run

    def unavailable(*args, **kwargs):
        if kwargs.get("index"):
            raise OSError("private details")
        return actual(*args, **kwargs)

    monkeypatch.setattr(room_checks, "_run", unavailable)
    report, checks = check(base, {"src/query.ts": base["src/query.ts"] + ".trim()"}, "query")
    assert report["status"] == "partial" and report["scopes"][0]["limitations"]
    assert "private details" not in str(report) and report["scopes"][0]["files"] == ["src/query.ts"]
    assert checks["compile"]["status"] == "passed"


def test_mixed_changes_do_not_suppress_independent_language_diagnostics():
    base = {**unrelated(), **unrelated("py"), "client.ts": "export const n: number = 1",
            "task.py": "answer = 1", "style.css": ""}
    changes = {"client.ts": 'export const n: number = "wrong"', "task.py": "answer = ", "style.css": "a{}"}
    report, checks = check(base, changes)
    assert checks["compile"]["files"] == ["task.py"]
    assert checks["types"]["files"] == ["client.ts"] and report["status"] == "failed"
    assert checks["unsupported"]["status"] == "skipped" and checks["unsupported"]["files"] == ["style.css"]
    assert {s["language"] for s in report["scopes"]} == {"js", "py"}
    assert all(len(s["files"]) == 1 and s["mode"] == "incremental" for s in report["scopes"])


def test_optional_stylesheet_does_not_drop_valid_source_or_count_as_fully_checked():
    base = {"src/query.ts": "export const query = (s:string) => s", "styles.css": ""}
    report, checks = check(base, {"src/query.ts": base["src/query.ts"] + ".trim()", "styles.css": "a{}"}, "query")
    assert report["status"] == "partial"
    assert checks["types"]["status"] == checks["behavior"]["status"] == "passed"
    assert checks["unsupported"]["files"] == ["styles.css"]


@pytest.mark.parametrize(("count", "size"), [(2049, 1), (33, 512 * 1024)])
def test_inventory_above_project_limits_is_rejected_before_loading_contents(monkeypatch, count, size):
    from app import managed_projects
    from app.target_registry import TargetProject

    project = TargetProject("external-test", "Test", "frontend", "ignored", ("src",), (), ("frontend",))

    def tree(_, command, *args, **kwargs):
        if command == "ls-tree":
            return b"".join(f"100644 blob {'1' * 40}\tsrc/a{i}.ts\0".encode() for i in range(count))
        assert command == "cat-file" and args == ("--batch-check",)
        return b"".join(oid + f" blob {size}\n".encode() for oid in kwargs["data"].splitlines())

    monkeypatch.setattr(managed_projects, "run_git", tree)
    with pytest.raises(ValueError, match="too large"):
        managed_projects._snapshot(None, project, "HEAD")


def test_snapshot_queries_only_permitted_blobs_in_bounded_batches(monkeypatch):
    from app import managed_projects
    from app.target_registry import TargetProject

    project = TargetProject("external-test", "Test", "frontend", "ignored", ("src",), (), ("frontend",))
    bodies = {f"{i:040x}".encode(): f"v{i}".encode() for i in range(324)}
    paths = {f"src/a{i}.ts": oid for i, oid in enumerate(bodies)}
    paths["src/copy.ts"] = paths["src/a0.ts"]
    paths.update({"src/.env": b"d" * 40, "private/no.ts": b"e" * 40, "src/large.ts": b"f" * 40})
    seen = []

    def git(_, command, *args, data=None):
        if command == "ls-tree":
            assert args == ("-rz", "--full-tree", "HEAD")
            return b"".join(b"100644 blob " + oid + b"\t" + p.encode() + b"\0" for p, oid in paths.items())
        assert command == "cat-file" and 1 <= len(data.splitlines()) <= 128
        output = bytearray()
        for oid in data.splitlines():
            if oid == b"f" * 40:
                assert args == ("--batch-check",)
                output.extend(oid + b" blob 524289\n")
                continue
            body = bodies[oid]
            output.extend(oid + f" blob {len(body)}\n".encode())
            if args == ("--batch",):
                seen.append(oid)
                output.extend(body + b"\n")
        return bytes(output)

    monkeypatch.setattr(managed_projects, "run_git", git)
    snapshot = managed_projects._snapshot(None, project, "HEAD")
    assert len(snapshot) == 325 and seen == list(bodies)
    assert snapshot["src/copy.ts"] == snapshot["src/a0.ts"]


def test_project_staging_is_bounded_and_preserves_exact_names_and_modes():
    from app.managed_projects import _index_files

    files = {f"src/file {i} 中文.ts": ("100755" if i % 3 == 0 else "100644", b"test") for i in range(2048)}
    staged, executable = [], []

    def git(*args, data):
        paths = data.decode().split("\0")
        assert paths.pop() == "" and 1 <= len(paths) <= 64
        assert args[0] == "update-index" and args[2:] == ("-z", "--stdin")
        (staged if args[1] == "--add" else executable).extend(paths)

    _index_files(git, files)
    assert staged == list(files)
    assert executable == [k for k, (mode, _) in files.items() if mode == "100755"]


def test_sibling_reads_reuse_ancestor_pins_but_still_reject_hardlinks(tmp_path, monkeypatch):
    import os
    from app import user_edit_files as access

    folder = tmp_path / "src"
    folder.mkdir()
    for name in ("a.py", "b.py", "c.py"):
        (folder / name).write_bytes(b"value = 1")
    os.link(folder / "c.py", folder / "link.py")
    pin = access._pin_directory
    calls = []

    def record(path):
        calls.append(path)
        return pin(path)

    monkeypatch.setattr(access, "_pin_directory", record)
    with access.UserEditFiles(tmp_path) as reader:
        assert reader.read("src/a.py") == reader.read("src/b.py") == b"value = 1"
        with pytest.raises(access.UserPatchError):
            reader.read("src/c.py")
    assert calls.count(folder) == 1


def test_read_only_batches_recheck_earlier_files_and_bound_open_handles(tmp_path, monkeypatch):
    from app import user_edit_files as access

    paths = [f"item{i}.py" for i in range(9)]
    for path in paths:
        (tmp_path / path).write_bytes(b"original")
    monkeypatch.setattr(access, "INVENTORY_BATCH", 3)
    opened = []
    read = access.UserEditFiles.read

    def observe(self, path):
        data = read(self, path)
        opened.append(len(self.files))
        return data

    monkeypatch.setattr(access.UserEditFiles, "read", observe)
    assert dict(access.read_inventory(tmp_path, paths)) == dict.fromkeys(paths, b"original")
    assert max(opened) == 3
    with pytest.raises(access.UserPatchConflict):
        for name, _ in access.read_inventory(tmp_path, paths):
            if name == paths[5]:
                (tmp_path / paths[0]).write_bytes(b"changed after the first batch")


def test_inventory_redaction_reuses_key_classification_but_never_reuses_values(monkeypatch):
    from app import process_environment as env

    calls = []
    classify = env._is_sensitive_key

    def record(name):
        calls.append(name)
        return classify(name)

    monkeypatch.setattr(env, "_is_sensitive_key", record)
    sample = {"AGENTHUB_TEST_CASE_API_KEY": "test-input-one", "PLAIN": "allowed"}
    assert env.redact_process_evidence("test-input-one", sample) != "test-input-one"
    sample["AGENTHUB_TEST_CASE_API_KEY"] = "test-input-two"
    assert env.redact_process_evidence("test-input-two", sample) != "test-input-two"
    assert env.redact_process_evidence("test-input-one", sample) == "test-input-one"
    assert calls.count("AGENTHUB_TEST_CASE_API_KEY") <= 1
    sample["OTHER_API_KEY"] = "new-test-value"
    assert env.redact_process_evidence("new-test-value", sample) != "new-test-value"


def test_project_over_demo_limit_is_browsable_and_split_delivery_checks_only_affected_code(
    runtime, tmp_path, monkeypatch
):
    files = {f"extra{i}.ts": "export const n = 1" for i in range(300)}
    files.update({"query.ts": "export const query = (s: string) => s\n",
                  "results.ts": "export const accepts = (a: number,b: number) => true\n"})
    db, client, url, data, root, source = project_room(runtime, tmp_path, monkeypatch, files=files)
    inventory = client.post(url.split("/bot-rooms")[0] + "/files", json={})
    assert inventory.is_success and len(inventory.json()["files"]) == len(files)
    assert not (root / "src/omitted.ts").exists()
    simulate(monkeypatch)
    endpoint = submit(client, url, data)
    run(db)
    ids = [c["runId"] for c in client.get(endpoint).json()["candidates"]]
    response = client.post(endpoint + "/evaluate", json=dict(profile="search", runIds=ids))
    assert response.is_success, response.text
    result, = response.json()["results"]
    assert result["status"] == "passed"
    assert result["scopes"][0]["totalFiles"] == 302
    assert result["scopes"][0]["files"] == ["src/query.ts", "src/results.ts"]
    assert client.get(endpoint).json()["evaluation"] == response.json()
    assert not git(source, "status", "--porcelain") and not git(root, "status", "--porcelain")
