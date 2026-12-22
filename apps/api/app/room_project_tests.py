"""Select baseline-owned test files and attach only bounded evidence to a candidate."""
import re

from app import room_test_sandbox as sandbox
from app.managed_projects import PROJECT_MAX_BYTES
from app.validation_policy import ValidationUnavailable, digest

TESTS = {
    "frontend": re.compile(r"\.(test|spec)\.[cm]?[jt]s$"),
    "backend": re.compile(r"(?:^|/)(?:test_[^/]+|[^/]+_test)\.py$"),
}
CODE = {"frontend": (".ts", ".mts", ".cts", ".js", ".mjs", ".cjs"), "backend": (".py",)}
RUNNERS = {"frontend": "Node.js · node:test", "backend": "Python · unittest"}


class SelectionError(ValueError):
    """Only fixed guidance, never project content."""


def discover(kind, baseline, plans):
    paths = sorted(name for name in baseline if TESTS[kind].search(name))
    if not paths:
        expected = "*.test.js、*.spec.ts 等" if kind == "frontend" else "test_*.py 或 *_test.py"
        raise SelectionError(f"授权基线中没有 {expected} 测试文件。")
    if len(paths) > sandbox.LIMITS["maxFiles"]:
        raise SelectionError("隔离测试最多支持 32 个测试文件，请缩小授权范围。")
    for _, changes in plans:
        if not changes or any(
            name not in baseline or name in paths or not name.endswith(CODE[kind])
            or re.search(r"(?:^|/)(?:tests?|__tests__)/|[.](test|spec)[.]", name, re.I)
            for name in changes
        ):
            raise SelectionError("只接受项目同语言的源码修改，测试、配置或其他文件有变化时无法运行。")
    return paths


def prepare(kind, baseline, plans):
    paths = discover(kind, baseline, plans)
    inputs = []
    for ids, changes in plans:
        files = {**baseline, **changes}
        size = sum(len(text.encode()) for text in files.values())
        if size > PROJECT_MAX_BYTES:
            raise SelectionError("应用候选后的快照超过 16 MiB。")
        inputs.append(dict(runIds=ids, changed=sorted(changes), snapshotDigest=digest(files), bytes=size))
    worker = sandbox.connect(kind)
    review = dict(
        kind=kind, runner=RUNNERS[kind], tests=paths, testDigest=digest({p: baseline[p] for p in paths}),
        imageId=worker.image, contextFingerprint=worker.context, policyDigest=sandbox.policy(kind),
        inputs=inputs, fileCount=len(baseline), limits=sandbox.LIMITS,
    )
    return worker, review


def attach(checked, worker, review, index, files):
    entry = review["inputs"][index]
    if (digest(files) != entry["snapshotDigest"] or sandbox.policy(worker.kind) != review["policyDigest"]
            or worker.image != review["imageId"] or worker.context != review["contextFingerprint"]):
        raise ValidationUnavailable("stale_review")
    evidence = worker.execute(files, review["tests"])
    checked["projectTests"] = dict(**evidence, snapshotDigest=entry["snapshotDigest"], **{
        k: review[k] for k in ("runner", "tests", "testDigest", "imageId", "contextFingerprint", "policyDigest")
    })
    if "total" in evidence:
        detail = (f"通过 {evidence['passed']}/{evidence['total']}，失败 {evidence['failed']}，"
                  f"跳过 {evidence['skipped']}")
    else:
        detail = {"timeout": "隔离测试超时", "runner": "测试进程异常退出或输出超限",
                  "incomplete": "用例为空、部分文件没有执行或结果无法核实"}[evidence["reason"]]
    # Script results replace the data-only examples. Preserve every static
    # check, including skipped Python types or missing TS declarations.
    checks = [c for c in checked["checks"] if c["kind"] not in {"behavior", "regression"}]
    checks.append(dict(kind="projectTests", status=evidence["status"], detail=detail, files=[]))
    checked["checks"] = checks
    statuses = {c["status"] for c in checks}
    checked["status"] = "failed" if "failed" in statuses else "partial" if "skipped" in statuses else "passed"
