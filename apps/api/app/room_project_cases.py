"""Parse data-only test cases from a verified baseline, never from a patch or request."""

from dataclasses import dataclass, field
from hashlib import sha256
import json
import re

from app.user_patch import validate_path

MANIFEST = "agenthub.tests.json"


class CaseError(ValueError):
    """Operator guidance. Only fixed messages and case numbers may be displayed."""


@dataclass
class Cases:
    targets: dict[str, tuple[str, int]] = field(default_factory=dict)
    examples: list[dict] = field(default_factory=list)
    evidence: dict | None = None
    reason: str = "未指定行为契约"


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise CaseError("项目用例清单包含重复字段")
    return obj


def _scalar(value):
    # Integers must be exactly representable in JS and Python.
    return (type(value) is int and abs(value) < 2**53
            or isinstance(value, str) and len(value.encode("utf-8")) <= 1024)


def project_cases(baseline, changes):
    paths = [p for p in baseline if p.rsplit("/", 1)[-1] == MANIFEST]
    if not paths:
        raise CaseError("基线中未找到 agenthub.tests.json，请确认清单已提交并在授权范围内")
    if len(paths) != 1:
        raise CaseError("基线中存在多份 agenthub.tests.json，请缩小导入范围")
    path = paths[0]
    if path in changes:
        raise CaseError("候选修改了项目用例清单，无法独立验收")
    raw = baseline[path].encode("utf-8")
    if len(raw) > 32768:
        raise CaseError("项目用例清单超过 32 KiB")
    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except (RecursionError, json.JSONDecodeError) as exc:
        raise CaseError("项目用例清单的 JSON 格式无效") from exc
    if (not isinstance(doc, dict) or set(doc) != {"version", "cases"}
            or type(doc["version"]) is not int or doc["version"] != 1
            or not isinstance(doc["cases"], list) or not 1 <= len(doc["cases"]) <= 64):
        raise CaseError("清单需指定 version 为 1，并在 cases 中提供 1 至 64 个用例")
    suite = Cases(examples=doc["cases"])
    for number, case in enumerate(suite.examples, 1):
        if not isinstance(case, dict) or set(case) != {"kind", "path", "function", "args", "expected"}:
            raise CaseError(f"项目用例第 {number} 项缺少必填字段或含额外字段")
        target, name, args = case["path"], case["function"], case["args"]
        if (case["kind"] not in ("behavior", "regression")
                or not isinstance(target, str) or target not in baseline
                or not target.endswith((".ts", ".js", ".py")) or target.endswith(".d.ts")
                or not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", name)
                or not isinstance(args, list) or not 1 <= len(args) <= 2 or not all(map(_scalar, args))
                or not (isinstance(case["expected"], bool) or _scalar(case["expected"]))):
            raise CaseError(f"项目用例第 {number} 项的目标、参数或预期结果无效")
        validate_path(target)
        if suite.targets.setdefault(target, (name, len(args))) != (name, len(args)):
            raise CaseError(f"项目用例第 {number} 项与同文件的函数名或参数个数不一致")
    if not changes.keys() <= suite.targets.keys():
        raise CaseError("项目用例未覆盖全部改动文件")
    suite.evidence = dict(path=path, digest=sha256(raw).hexdigest(),
                          total=len(suite.examples), targets=sorted(suite.targets))
    suite.reason = "清单未提供此类用例"
    return suite
