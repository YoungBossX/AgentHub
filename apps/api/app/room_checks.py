"""Fixed, non-executing profiles for independent and combined project candidates."""

import json
import operator
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from app.automatic_validation import validation_environment
from app.room_check_scope import UNAVAILABLE, select_files
from app.room_project_cases import CaseError, Cases, MANIFEST, project_cases
from app.validation_process import start_process, stop_process
from app.worktrees import repo_root

POLICY = "agenthub.room-checks.v2"
JS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
PROFILES = {"source": (), "query": ("query",), "results": ("results",), "search": ("query", "results")}
EXAMPLES = {
    "query": {
        "behavior": [(("  code ",), "code"), ((" \t\n",), ""), (("\u00a0Test",), "Test"), (("x \n",), "x")],
        "regression": [(("",), ""), (("A  b",), "A  b"), (("文 本",), "文 本")],
    },
    "results": {
        "behavior": [((1, 2), False), ((4, 3), False), ((0, 1), False), ((10, 100), False)],
        "regression": [((0, 0), True), ((1, 1), True), ((120, 120), True)],
    },
}
STRINGS = {
    "trim": str.strip,
    "trimStart": str.lstrip,
    "trimEnd": str.rstrip,
    "toLowerCase": str.lower,
    "toUpperCase": str.upper,
}
NUMBERS = {
    "===": operator.eq,
    "!==": operator.ne,
    "<": operator.lt,
    ">": operator.gt,
    "<=": operator.le,
    ">=": operator.ge,
}
# ECMAScript includes BOM and excludes e.g. NEXT LINE, unlike Python strip.
JS_SPACE = "\t\n\v\f\r \u00a0\u1680\u2028\u2029\u202f\u205f\u3000\ufeff" + "".join(
    chr(code) for code in range(0x2000, 0x200B)
)
RISKS = [
    (r"@ts-(?:nocheck|ignore|expect-error)|\btype:\s*ignore\b|eslint-disable", "抑制检查"),
    (
        r"\b(?:eval|exec|Function|__import__|require|open|fetch|connect|spawn|subprocess|child_process)\s*[\.(]"
        r"|node:(?:child_process|fs|net)|\bos\.(?:system|popen)\b",
        "执行、文件或网络调用",
    ),
    (r"^(?:<{7}|={7}|>{7})(?:\s|$)", "遗留合并标记"),
]


def _run(language, files, before, *, index=False, targets=None, syntax_only=False, types_only=False, timeout=20):
    if language == "py":
        argv = [sys.executable, "-B", "-I", "-S", str(Path(__file__).with_name("room_check_py.py"))]
    else:
        node = shutil.which("node")
        compiler = repo_root() / "apps/demo/node_modules/typescript/lib/typescript.js"
        if not node or not compiler.is_file():
            raise OSError("Missing local compiler")
        argv = [
            node,
            "--max-old-space-size=256",
            str(Path(__file__).with_name("room_check_ts.cjs")),
            str(compiler),
        ]
    payload = dict(files=files, before=before, index=index, targets=targets or {},
                   syntaxOnly=syntax_only, typesOnly=types_only)
    data = json.dumps(payload, ensure_ascii=False).encode()
    with tempfile.TemporaryDirectory(prefix="agenthub-check-") as empty:
        process = start_process(
            argv,
            cwd=empty,
            env=validation_environment(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        try:
            raw, _ = process.communicate(data, timeout=timeout)
            if process.returncode or len(raw) > (1024 if index else 128) * 1024:
                raise ValueError("Unavailable result")
            return json.loads(raw)
        finally:
            stop_process(process)


def _value(form, args, js):
    op, *values = form
    if op == "arg":
        return args[values[0]]
    if op in ("bool", "int"):
        return values[0]
    a = _value(values[0], args, js)
    if op in STRINGS and type(a) is str:
        if js and op.startswith("trim"):
            return STRINGS[op](a, JS_SPACE)
        return STRINGS[op](a)
    if op in NUMBERS and type(a) is int:
        b = _value(values[1], args, js)
        if type(b) is int:
            return NUMBERS[op](a, b)
    raise ValueError("Unsupported expression")


def _check(kind, status, detail, files=(), **extra):
    return dict(kind=kind, status=status, detail=detail, files=sorted(set(files)), **extra)


def _diagnostic(kind, errors, compiler):
    if not errors:
        return _check(kind, "passed", compiler + " · 固定参数")
    details = [f'{e["file"]} 第 {e["line"]} 行 · {e["code"]}' for e in errors[:3]]
    return _check(kind, "failed", "，".join(details), [e["file"] for e in errors if e["file"]])


def _review(before, changes, removed):
    issues = [(name, "移除公开声明") for name in removed]
    for path, updated in changes.items():
        if not updated.strip() and before[path].strip():
            issues.append((path, "清空文件"))
        if path.rsplit("/", 1)[-1] == MANIFEST or re.search(
            r"(?:^|/)(?:tests?|__tests__)/|[.](?:test|spec)[.]|(?:^|/)test_[^/]*\.py$|_test\.py$", path, re.I
        ):
            issues.append((path, "修改测试文件"))
        for pattern, label in RISKS:
            if len(re.findall(pattern, updated, re.M)) > len(re.findall(pattern, before[path], re.M)):
                issues.append((path, label))
    if issues:
        return _check(
            "review", "failed", "，".join(f"{k} · {v}" for k, v in issues[:3]), [k for k, _ in issues]
        )
    return _check("review", "passed", "静态规则未发现新增风险，仍需人工审查")


def _cases(profile, baseline, changes):
    if profile == "project":
        try:
            return project_cases(baseline, changes)
        except CaseError as exc:
            return Cases(reason=str(exc))
        except ValueError:
            return Cases(reason="请检查基线 agenthub.tests.json 的路径和参数格式")
    suite = Cases()
    for name in PROFILES[profile]:
        paths = [f"src/{name}.{ext}" for ext in ("ts", "js", "py") if f"src/{name}.{ext}" in baseline]
        if len(paths) != 1:
            return Cases(reason=f"未识别唯一的 src/{name} 纯函数")
        path = paths[0]
        suite.targets[path] = ("query", 1) if name == "query" else ("accepts", 2)
        for kind, examples in EXAMPLES[name].items():
            suite.examples.extend(dict(path=path, args=a, expected=e, kind=kind) for a, e in examples)
    return suite


def _examples(kind, suite, forms):
    selected = [(i, c) for i, c in enumerate(suite.examples, 1) if c["kind"] == kind]
    if not selected:
        return _check(kind, "skipped", suite.reason)
    failed, unavailable = {}, []
    for number, case in selected:
        path, expected = case["path"], case["expected"]
        try:
            actual = _value(forms[path], case["args"], not path.endswith(".py"))
        except (TypeError, KeyError, ValueError, IndexError):
            unavailable.append(number)
            continue
        if type(actual) is not type(expected) or actual != expected:
            failed[number] = path
    count = len(selected)
    passed = count - len(failed) - len(unavailable)
    detail = ("项目用例" if suite.evidence else "固定样例") + f"通过 {passed}/{count}"
    if failed and suite.evidence:
        detail += "，第 " + "、".join(map(str, list(failed)[:5])) + " 项失败"
    if unavailable:
        detail += f"，{len(unavailable)} 项未执行，需可识别的单一纯函数"
    return _check(
        kind,
        "failed" if failed else "skipped" if unavailable else "passed",
        detail,
        failed.values(),
        total=count,
        passed=passed,
    )


def _compile(language, baseline, files, changes, batches, scope, targets, partial_types):
    combined = dict(compile=[], types=[], forms={}, removed=[])
    checked = []
    completed = 0
    deadline = time.monotonic() + 20
    joint = language == "js" and len(batches) > 1 and not scope["limitations"]
    syntax_only = joint or bool(scope["limitations"])
    for batch in batches:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            scope["limitations"].append("编译时间预算已用尽")
            break
        subset = {k: files[k] for k in batch}
        try:
            before = {k: baseline[k] for k in batch if k in changes}
            result = _run(language, subset, before, targets=targets, syntax_only=syntax_only, timeout=remaining)
        except UNAVAILABLE:
            reason = "检查器不可用、超时或超出资源限制"
            if reason not in scope["limitations"]:
                scope["limitations"].append(reason)
            continue
        checked.extend(batch)
        completed += 1
        combined.update(compiler=result["compiler"], missing=result.get("missing"))
        combined["forms"].update(result["forms"])
        for key in ("compile", "types", "removed"):
            combined[key].extend(result.get(key, []))
    # A series of independent syntax passes cannot check cross-batch consumers.
    # A closed subset can prove failures but cannot grant a full type pass.
    if (joint or partial_types) and completed == len(batches) and not combined["compile"]:
        remaining = deadline - time.monotonic()
        try:
            if remaining <= 0:
                raise ValueError("Type check deadline expired")
            subset = {k: files[k] for k in partial_types or checked}
            result = _run("js", subset, {}, types_only=True, timeout=remaining)
            combined.update(types=result["types"], missing=result["missing"])
            if partial_types and not result["missing"]:
                scope["partialTypeFiles"] = sorted(partial_types)
        except UNAVAILABLE:
            scope["limitations"].append("联合类型检查未完成，已保留各批编译结果")
    scope["files"] = sorted(checked)
    scope["batches"] = len(batches)
    scope["completedBatches"] = completed
    scope["checkedBytes"] = sum(len(files[p].encode()) for p in checked)
    return combined if checked else None


def _diagnostics(language, scope, batches, result):
    if not result:
        return [_check(k, "skipped", "检查器不可用、超时或超出资源限制") for k in ("compile", "types")]
    if not result["compile"] and sum(map(len, batches)) != len(scope["files"]):
        compile_check = _check("compile", "skipped", "部分检查批次未完成编译")
    else:
        compile_check = _diagnostic("compile", result["compile"], result["compiler"])
    if language == "py":
        types = _check("types", "skipped", "未配置 Python 类型检查")
    elif partial := scope.get("partialTypeFiles"):
        if result["types"]:
            types = _diagnostic("types", result["types"], result["compiler"])
        else:
            types = _check("types", "skipped", f"依赖不完整，仅核对了 {len(partial)}/{len(scope['files'])} 个文件的类型")
    elif scope["limitations"] or result.get("missing") or result["compile"]:
        types = _check("types", "skipped", "编译未通过、依赖不完整或所需声明未导入")
    else:
        compiler = result["compiler"] + (" · 跨批联合检查" if len(batches) > 1 else "")
        types = _diagnostic("types", result["types"], compiler)
    return compile_check, types


def _status(checks):
    statuses = {c["status"] for c in checks}
    return "failed" if "failed" in statuses else "skipped" if "skipped" in statuses else "passed"


def check_snapshot(baseline, changes, profile):
    # A stylesheet or a second language must not suppress checks on code.
    suite = _cases(profile, baseline, changes)
    sources = {**baseline, **changes}
    unsupported = set(changes)
    scopes, removed, forms = [], [], {}
    groups = []
    for language, suffix in (("js", JS), ("py", ".py")):
        changed = {p: v for p, v in changes.items()
                   if p.endswith(suffix) and not p.endswith((".d.ts", ".d.cts", ".d.mts"))}
        if not changed:
            continue
        unsupported.difference_update(changed)
        files = {k: v for k, v in sources.items() if k.endswith(suffix)}
        scope, batches, partial_types = select_files(language, files, changed, suite.targets, _run)
        result = _compile(language, baseline, files, changed, batches, scope, suite.targets, partial_types)
        scopes.append(scope)
        groups.append(_diagnostics(language, scope, batches, result))
        if result:
            removed.extend(result["removed"])
            if not result["compile"]:
                forms.update(result["forms"])
    checks = []
    for items in zip(*groups):
        checks.append(_check(items[0]["kind"], _status(items), "，".join(c["detail"] for c in items),
                             [p for c in items for p in c["files"]]))
    if not groups:
        checks.extend(_check(k, "skipped", "仅支持 JS/TS 或 Python 源文件") for k in ("compile", "types"))
    elif unsupported:
        checks.append(_check("unsupported", "skipped", "以下改动仅做规则审查", unsupported))
    checks.extend(_examples(k, suite, forms) for k in ("behavior", "regression"))
    checks.append(_review(baseline, changes, removed))
    status = _status(checks)
    return dict(status="partial" if status == "skipped" else status, checks=checks,
                scopes=scopes, projectCases=suite.evidence)
