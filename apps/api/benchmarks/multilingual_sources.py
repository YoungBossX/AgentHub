"""Rebuild pinned source pairs from local Git mirrors. No checkout or upstream scripts."""
import argparse
import json
from pathlib import Path
import posixpath
import re
import subprocess

from benchmarks.coding_eval import API, require
from benchmarks.history_sources import oid

BASE = API / "evals/coding-v4"
REPOS = {
    "mi": ("more-itertools/more-itertools", "py", ["more_itertools/more.py", "more_itertools/recipes.py"]),
    "bo": ("mahmoud/boltons", "py", ["boltons/mathutils.py", "boltons/iterutils.py", "boltons/strutils.py"]),
    "ts": ("toss/es-toolkit", "ts", ["src/math/sum.ts", "src/math/mean.ts", "src/string/capitalize.ts"]),
    "arr": ("d3/d3-array", "js", ["src/ascending.js", "src/descending.js", "src/bisect.js", "src/max.js"]),
    "fmt": ("d3/d3-format", "js", ["src/locale.js", "src/exponent.js"]),
    "rgb": ("d3/d3-color", "js", ["src/color.js", "src/lab.js", "src/hsl.js"]),
}
# Public identifiers do not reveal a target file. Levels refer to reasoning scope, not pass rates.
TASKS = """
p01 mi af341af medium
p02 mi 71e070b easy
p03 mi d032cab easy
p04 mi 6b1907d hard
p05 mi f51a53b medium
p06 mi c629214 hard
p07 bo d12d86a medium
p08 bo 4aa77cd medium
p09 bo 766b554 easy
p10 bo c1c25da easy
t01 ts 566a9f54 medium
t02 ts 6b053cf5 hard
t03 ts 294f94fc medium
t04 ts f85cb30c easy
t05 ts dd01f8ff medium
t06 ts 3fa33c95 medium
t07 ts c6e9b7c5 hard
t08 ts 22ca9074 easy
t09 ts cb812b2a hard
t10 ts 2950de59 medium
j01 arr 24c015e hard
j02 arr 2e7ffcc hard
j03 arr 4e126a7 medium
j04 arr 68fb588 medium
j05 arr 5cbc1e3 easy
j06 fmt 17585db medium
j07 fmt 228409f medium
j08 fmt 73413b9 easy
j09 fmt 6522f86 easy
j10 rgb 96947ed medium
"""
PINS = [line.split() for line in TASKS.strip().splitlines()]


def pair(directory, pin, blobs):
    name, code, short, level = pin
    repo, ext, adjacent = REPOS[code]

    def git(*args):
        return subprocess.check_output(["git", "-C", str(directory), *args]).decode("utf8")

    fix = git("rev-parse", short+"^{commit}").strip()
    parent = git("rev-parse", fix+"^").strip()
    files = set(git("ls-tree", "-r", "--name-only", parent).splitlines())
    paths = git("diff", "--no-renames", "--name-only", parent, fix).splitlines()
    changed = [p for p in paths if p.startswith(("src/", "boltons/", "more_itertools/"))
               and p.endswith("."+ext) and not p.endswith((".test.ts", ".spec.ts", ".d.ts"))]
    require(changed and set(changed) <= files, "Non-replacement fix: "+name)
    pending = changed + [p for p in adjacent if p in files]
    base, patch = {}, {}
    while pending:
        path = pending.pop()
        if path in base:
            continue
        require(path in files, name+" missing "+path)
        for rev, group in ((parent, base), (fix, patch)):
            if rev == fix and path not in changed:
                continue
            raw = git("cat-file", "blob", rev+":"+path)
            key = oid(raw)
            require(key == git("rev-parse", rev+":"+path).strip(), "Git blob drift")
            group[path] = key
            blobs[key] = raw
            if ext != "py":
                for dep in re.findall(r'''(?m)^\s*(?:import|export)\s+[^;]*?\bfrom\s+["'](\.[^"']+)["']''', raw):
                    target = posixpath.normpath(posixpath.join(posixpath.dirname(path), dep))
                    pending.append(target if target in files else target+"."+ext)
    license_text = git("cat-file", "blob", parent+":LICENSE")
    license_id = oid(license_text)
    blobs[license_id] = license_text
    return dict(id=name, language=ext, level=level, repo=repo, parent=parent, fix=fix,
                license=license_id, base=base, patch=patch)


def reconstruct(mirrors):
    blobs, rows = {}, []
    for pin in PINS:
        repo = REPOS[pin[1]][0].split("/")[1]
        directory = next(d/repo for d in mirrors if (d/repo).is_dir())
        row = pair(directory, pin, blobs)
        print(pin[0], len(row["base"]), *row["patch"], flush=True)
        rows.append(row)
    return dict(sources=rows, blobs=blobs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mirrors", nargs="+", type=Path)
    parser.add_argument("--export", type=Path)
    opts = parser.parse_args()
    data = reconstruct(opts.mirrors)
    if opts.export:
        with opts.export.open("x", encoding="utf8", newline="\n") as out:
            json.dump(data, out, sort_keys=True, ensure_ascii=True, indent=2)
            out.write("\n")
    else:
        require(data == json.loads((BASE/"sources.json").read_text(encoding="utf8")), "Source mismatch")
