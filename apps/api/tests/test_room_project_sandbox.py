"""No provider or daemon is involved in these policy and lifecycle checks."""

import io
import json
import sys
import tarfile
from threading import Event

import pytest

from app import room_project_tests as tests, room_test_sandbox as sandbox
from app.config import Settings
from app.container_runtime import run_cli
from app.validation_policy import ValidationUnavailable


def test_disabled_by_default_and_no_native_or_remote_fallback(monkeypatch):
    default = Settings(_env_file=None, project_tests_enabled=False)
    assert Settings.model_fields["project_tests_enabled"].default is False
    monkeypatch.setattr(sandbox, "get_settings", lambda: default)
    monkeypatch.setattr(sandbox, "inspect_context", lambda *args: pytest.fail("Unexpected Docker probe"))
    with pytest.raises(ValidationUnavailable):
        sandbox.connect("frontend")
    default.project_tests_enabled = True
    default.validation_docker_context = "tcp://remote"
    default.validation_frontend_image_id = "sha256:" + "e" * 64
    with pytest.raises(ValidationUnavailable):
        sandbox.connect("frontend")
    default.validation_docker_context = "local"
    default.validation_frontend_image_id = "latest"
    with pytest.raises(ValidationUnavailable):
        sandbox.connect("frontend")


def test_bounded_cli_streams_input_without_command_line_or_file_arguments():
    payload = b"x" * 1048576
    result = run_cli([sys.executable, "-I", "-S", "-c",
                      "import sys;print(len(sys.stdin.buffer.read()), len(sys.argv))"],
                     Event(), input_data=payload, timeout=5, strict_limit=True)
    assert result["status"] == "passed" and result["stdout"].strip() == b"1048576 1"


def test_only_unchanged_baseline_tests_are_selectable_and_snapshots_are_frozen():
    base = {"src/f.js": "old", "src/one.test.js": "test", "src/two.spec.mjs": "other",
            "src/unrelated.py": "", "src/package.json": "{}"}
    paths = tests.discover("frontend", base, [(["one"], {"src/f.js": "new"})])
    assert paths == ["src/one.test.js", "src/two.spec.mjs"]
    for changed in ("src/one.test.js", "src/package.json", "src/unrelated.py", "src/other.ts"):
        with pytest.raises(ValueError):
            tests.discover("frontend", base, [(["one"], {changed: "changed"})])
    with pytest.raises(ValueError):
        tests.discover("backend", base, [(["two"], {"src/unrelated.py": "new"})])
    suite = {**base, **{f"src/t{i}.test.ts": "" for i in range(33)}}
    with pytest.raises(ValueError):
        tests.discover("frontend", suite, [(["one"], {"src/f.js": "new"})])
    python = {"pkg/test_age.py": "", "pkg/other_test.py": "", "pkg/age.py": "age"}
    assert tests.discover("backend", python, [(["two"], {"pkg/age.py": "edit"})]) == [
        "pkg/other_test.py", "pkg/test_age.py"]


def test_wire_snapshot_contains_only_regular_nonexecutable_approved_text():
    files = {"src/模块/a.ts": "text", "src/模块/odd name.ts": "sample"}
    with tarfile.open(fileobj=io.BytesIO(sandbox.archive(files))) as archive:
        assert archive.getnames() == sorted(files)
        for entry in archive:
            assert entry.isfile() and entry.mode == 0o444
            assert archive.extractfile(entry).read().decode() == files[entry.name]
    for name in ("../x", ".env", "/work/override", "src/.git/HEAD", "src/node_modules/dependency.js",
                 "src/.env.local", "src/a\0b.js", "src/secrets/test.js"):
        with pytest.raises(ValueError):
            sandbox.archive({name: "private"})


def test_create_is_ephemeral_and_unprivileged_without_mounts_or_custom_argv():
    image = "sha256:" + "0" * 64
    args = sandbox.create_args(image, "a" * 32)
    assert args[:3] == ["run", "--detach", "--rm"] and args[-2:] == [image, "75"]
    for flag, expected in [("--network", "none"), ("--pull", "never"), ("--cap-drop", "ALL"),
                           ("--security-opt", "no-new-privileges"), ("--entrypoint", "/bin/sleep"),
                           ("--cpus", "1"), ("--pids-limit", "64"), ("--user", "10001:10001"),
                           ("--log-driver", "none"), ("--memory", str(384 << 20))]:
        assert args[args.index(flag) + 1] == expected
    assert "--read-only" in args and not set(args).intersection({"--volume", "-v", "--mount", "--privileged"})
    assert "noexec" in args[args.index("--tmpfs") + 1]


@pytest.mark.parametrize("stdout", [
    b"", b"0", b"passed", b'{"passed":9}', b'{"total":0,"failed":0,"skipped":0,"files":1}',
    b'{"total":1,"failed":false,"skipped":0,"files":1}', b'{"total":1,"failed":2,"skipped":0,"files":1}',
    b'{"total":1,"failed":0,"skipped":0,"files":0}', b'{"total":1,"failed":0,"skipped":0,"files":1,"extra":true}',
])
def test_zero_tests_invalid_output_or_missing_files_never_pass(stdout):
    evidence = sandbox.outcome(dict(status="passed", stdout=stdout, stderr=b"", exitCode=0), 1)
    assert evidence["status"] != "passed"


@pytest.mark.parametrize(("failed", "skipped", "status"), [(0,0,"passed"), (0,1,"skipped"), (1,0,"failed")])
def test_results_are_bounded_and_never_forward_logs(failed, skipped, status):
    data = json.dumps(dict(total=3, failed=failed, skipped=skipped, files=1)).encode()
    raw = dict(status="passed", stdout=data, stderr=b"private-output", exitCode=0)
    result = sandbox.outcome(raw, 1)
    assert result["status"] == status and result["passed"] == 3 - failed - skipped
    assert "private-output" not in str(result)
    for cause in ("timeout", "failed", "output_limit"):
        assert sandbox.outcome({**raw, "status": cause}, 1)["status"] != "passed"
    assert sandbox.outcome({**raw, "exitCode": 1}, 1)["status"] != "passed"


def test_stopped_or_blocked_input_cannot_defeat_cli_timeout():
    result = run_cli([sys.executable, "-I", "-S", "-c", "import time; time.sleep(20)"],
                     Event(), input_data=b"x" * 1048576, timeout=0.3)
    assert result["status"] == "timeout" and result["durationMs"] < 8000


class LocalEngine:
    cid = "b" * 64
    image = "sha256:" + "f" * 64
    nonce = None
    removed = False
    changed = False

    def ensure_context(self):
        if self.changed:
            raise ValidationUnavailable("changed")

    def metadata(self, args, **kwargs):
        assert args == ["container", "inspect", self.cid]
        return [dict(Id=self.cid, Name="/agenthub-tests-" + self.nonce, Image=self.image,
                     Config=dict(Labels={sandbox.LABEL: self.nonce}))]

    def call(self, args, **kwargs):
        if args[0] == "run":
            self.nonce = args[args.index("--label") + 1].split("=")[1]
            return dict(status="passed", stdout=self.cid.encode())
        if args[:2] == ["container", "ls"]:
            return dict(status="passed", stdout=b"" if self.removed else self.cid.encode())
        if args[:2] == ["container", "rm"]:
            assert args[2:] == ["--force", self.cid]
            self.removed = True
            return dict(status="passed", stdout=self.cid.encode())
        pytest.fail("Unverified worker must not receive any source or tests")


def test_refused_container_receives_no_bytes_and_cleanup_is_id_bound():
    engine = LocalEngine()
    worker = sandbox.Sandbox("frontend", engine.image, engine)
    with pytest.raises(ValidationUnavailable):
        worker.execute({"src/case.test.js": ""}, ["src/case.test.js"])
    assert engine.removed


@pytest.mark.parametrize("mismatch", ["id", "nonce", "image", "daemon"])
def test_refuse_removal_on_any_ownership_mismatch(mismatch):
    engine = LocalEngine()
    engine.nonce = "1" * 32
    worker = sandbox.Sandbox("frontend", "sha256:" + "d" * 64 if mismatch == "image" else engine.image, engine)
    engine.changed = mismatch == "daemon"
    with pytest.raises(sandbox.CleanupRequired):
        worker._remove("e" * 64 if mismatch == "id" else engine.cid, "2" * 32 if mismatch == "nonce" else engine.nonce)
    assert not engine.removed


def test_missing_create_response_recovers_only_its_known_unique_nonce():
    engine = LocalEngine()
    engine.nonce = "c" * 32
    worker = sandbox.Sandbox("frontend", engine.image, engine)
    worker._remove(None, engine.nonce)
    assert engine.removed


def test_absent_label_does_not_prove_a_known_container_is_gone(monkeypatch):
    engine = LocalEngine()
    worker = sandbox.Sandbox("frontend", engine.image, engine)
    monkeypatch.setattr(worker, "_ids", lambda selector: [engine.cid] if selector == "id=" + engine.cid else [])
    with pytest.raises(sandbox.CleanupRequired):
        worker._remove(engine.cid, "2" * 32)
    assert not engine.removed
