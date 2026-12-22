"""Bounded slices of a verified, in-memory language inventory."""

from collections import deque
import subprocess

MAX_FILES = 64
MAX_BYTES = 512 * 1024
MAX_BATCHES = 8
MAX_TYPE_FILES = 256
MAX_TYPE_BYTES = 2 * 1024 * 1024
UNAVAILABLE = (OSError, subprocess.SubprocessError, ValueError)


def _affected(paths, changed, roots, graph):
    # Traverse callers of changes only. Callers of shared libraries used by
    # those callers are unrelated. Include their dependencies in the other direction.
    forward = graph["edges"]
    backward = [[] for _ in paths]
    for idx, imports in enumerate(forward):
        for target in imports:
            backward[target].append(idx)
    queue = deque((i, True) for i, path in enumerate(paths) if path in changed)
    queue.extend((i, False) for i, path in enumerate(paths) if path in roots)
    visited, order = set(), {}
    while queue:
        idx, reverse = queue.popleft()
        if (idx, reverse) in visited:
            continue
        visited.add((idx, reverse))
        order[paths[idx]] = idx
        queue.extend((i, False) for i in sorted(forward[idx]))
        if reverse:
            queue.extend((i, True) for i in backward[idx])
    # Exclude modules with unknown dependencies and their transitive callers
    # from partial type diagnostics. An unresolved test framework must not
    # hide an error in a self-contained production module.
    selected = set(order.values())
    unresolved = selected.intersection(graph["incomplete"])
    queue = deque(unresolved)
    while queue:
        for caller in backward[queue.popleft()]:
            if caller in selected and caller not in unresolved:
                unresolved.add(caller)
                queue.append(caller)
    return list(order), {paths[i] for i in unresolved}


def select_files(language, files, changes, targets, run):
    paths = sorted(files)
    sizes = {k: len(v.encode()) for k, v in files.items()}
    large = len(files) > MAX_FILES or sum(sizes.values()) > MAX_BYTES
    limitations = []
    indexed = True
    affected = paths
    partial_types = []
    if large:
        roots = set(targets)
        roots.update(path for path in paths if path.endswith((".d.ts", ".d.mts", ".d.cts")))
        try:
            graph = run(language, {p: files[p] for p in paths}, {}, index=True)
            affected, unresolved = _affected(paths, changes, roots, graph)
            if unresolved:
                limitations.append("涉及未解析的导入或动态依赖")
                if language == "js" and not any(p.endswith((".d.ts", ".d.mts", ".d.cts")) for p in unresolved):
                    partial_types = [p for p in affected if p not in unresolved]
            elif graph.get("dynamic"):
                limitations.append("其他模块存在动态导入，无法确认所有调用方")
            if graph.get("ambiguousAlias"):
                limitations.append("无法确定 @/ 对应的 src 目录，可能遗漏调用方")
        except UNAVAILABLE:
            indexed = False
            affected = sorted(changes)
            limitations.append("依赖索引不可用，仅检查改动文件")

    # Never discard a change in order to fit the dependency budget. Separate
    # syntax batches cannot establish cross-file type correctness.
    batches, size = [[]], 0
    for path in affected:
        if sizes[path] > MAX_BYTES:
            raise ValueError("File exceeds the managed file limit")
        if len(batches[-1]) >= MAX_FILES or size + sizes[path] > MAX_BYTES:
            if len(batches) >= MAX_BATCHES and path not in changes:
                break
            batches.append([])
            size = 0
        batches[-1].append(path)
        size += sizes[path]
    if language == "js" and (
        len(affected) > MAX_TYPE_FILES or sum(sizes[p] for p in affected) > MAX_TYPE_BYTES
    ):
        partial_types = []
        limitations.append("超过联合类型检查预算（256 个文件或 2 MiB），仅分批编译")
    if sum(map(len, batches)) != len(affected):
        partial_types = []
        limitations.append("已达增量预算，仍有受影响文件未检查")
    scope = dict(
        mode="incremental" if large else "full",
        language=language,
        totalFiles=len(files),
        affectedFiles=len(affected) if indexed else None,
        limitations=limitations,
    )
    return scope, batches, partial_types
