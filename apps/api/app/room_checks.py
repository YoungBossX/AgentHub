"""Fixed, non-executing profiles for independent and combined project candidates."""

import json
import operator
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from app.automatic_validation import validation_environment
from app.validation_process import start_process, stop_process
from app.worktrees import repo_root

POLICY = "agenthub.room-checks.v1"
JS = (".ts", ".tsx", ".js", ".jsx")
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
RISKS = [
    (r"@ts-(?:nocheck|ignore|expect-error)|\btype:\s*ignore\b|eslint-disable", "抑制检查"),
    (
        r"\b(?:eval|exec|Function|__import__|require|open|fetch|connect|spawn|subprocess|child_process)\s*[\.(]"
        r"|node:(?:child_process|fs|net)|\bos\.(?:system|popen)\b",
        "执行、文件或网络调用",
    ),
    (r"^(?:<{7}|={7}|>{7})(?:\s|$)", "遗留合并标记"),
]


def _run(language, files, before):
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
    data = json.dumps(dict(files=files, before=before), ensure_ascii=False).encode()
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
            raw, _ = process.communicate(data, timeout=20)
            if process.returncode or len(raw) > 128 * 1024:
                raise ValueError("Unavailable result")
            return json.loads(raw)
        finally:
            stop_process(process)


def _value(form, args):
    op, *values = form
    if op == "arg":
        return args[values[0]]
    if op == "bool":
        return values[0]
    a = _value(values[0], args)
    if op in STRINGS and type(a) is str:
        return STRINGS[op](a)
    if op in NUMBERS and type(a) is int:
        b = _value(values[1], args)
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
        if re.search(r"(?:^|/)(?:tests?|__tests__)/|[.](?:test|spec)[.]", path):
            issues.append((path, "修改测试文件"))
        for pattern, label in RISKS:
            if len(re.findall(pattern, updated, re.M)) > len(re.findall(pattern, before[path], re.M)):
                issues.append((path, label))
    if issues:
        return _check(
            "review", "failed", "，".join(f"{k} · {v}" for k, v in issues[:3]), [k for k, _ in issues]
        )
    return _check("review", "passed", "静态规则未发现新增风险，仍需人工审查")


def _examples(kind, profile, forms):
    if not PROFILES[profile]:
        return _check(kind, "skipped", "未指定行为契约")
    failed, count = [], 0
    for name in PROFILES[profile]:
        paths = [f"src/{name}.{ext}" for ext in ("ts", "js", "py") if f"src/{name}.{ext}" in forms]
        if len(paths) != 1 or not forms[paths[0]]:
            return _check(kind, "skipped", f"未识别唯一的 src/{name} 纯函数")
        path = paths[0]
        for args, expected in EXAMPLES[name][kind]:
            try:
                actual = _value(forms[path], args)
            except (TypeError, KeyError, ValueError, IndexError):
                return _check(kind, "skipped", "表达式超出固定检查范围")
            count += 1
            if type(actual) is not type(expected) or actual != expected:
                failed.append(path)
    return _check(
        kind,
        "failed" if failed else "passed",
        f"固定样例通过 {count - len(failed)}/{count}",
        failed,
        total=count,
        passed=count - len(failed),
    )


def check_snapshot(baseline, changes, profile):
    # The full snapshot is supplied by the server. Only code in the changed
    # language is visible to the compiler. No configuration or plugins are loaded.
    language = (
        "py"
        if all(k.endswith(".py") for k in changes)
        else "js" if all(k.endswith(JS) and not k.endswith(".d.ts") for k in changes) else None
    )
    result = None
    why = "仅支持同一语言的 JS/TS 或 Python 源文件"
    if language:
        files = {
            k: v for k, v in {**baseline, **changes}.items() if k.endswith(".py" if language == "py" else JS)
        }
        if len(files) <= 64 and sum(len(v.encode()) for v in files.values()) <= 512 * 1024:
            try:
                result = _run(language, files, {k: baseline[k] for k in changes})
            except (OSError, subprocess.SubprocessError, ValueError):
                why = "检查器不可用、超时或超出资源限制"
        else:
            why = "超过 64 个文件或 512 KiB 的检查上限"
    if not result:
        checks = [_check(k, "skipped", why) for k in ("compile", "types", "behavior", "regression")]
        checks.append(_review(baseline, changes, []))
    else:
        checks = [_diagnostic("compile", result["compile"], result["compiler"])]
        if language == "py" or result.get("missing") or result["compile"]:
            checks.append(
                _check(
                    "types",
                    "skipped",
                    "未配置 Python 类型检查" if language == "py" else "编译未通过或所需声明未导入",
                )
            )
        else:
            checks.append(_diagnostic("types", result["types"], result["compiler"]))
        forms = result["forms"] if not result["compile"] else {}
        checks.extend(_examples(k, profile, forms) for k in ("behavior", "regression"))
        checks.append(_review(baseline, changes, result["removed"]))
    statuses = {c["status"] for c in checks}
    status = "failed" if "failed" in statuses else "partial" if "skipped" in statuses else "passed"
    return dict(status=status, checks=checks)
