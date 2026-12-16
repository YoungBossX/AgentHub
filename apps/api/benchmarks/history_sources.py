"""Read-only reconstruction from operator-provided bare mirrors. Never runs upstream code."""
import argparse
from hashlib import sha1
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
import subprocess

from benchmarks.coding_eval import API, read, require

BASE = API / "evals/coding-v3"
UPSTREAM = {
    "rank": ("d3/d3-array", "f005cf8581fd23b1e98be69a84f6535873df10c4"),
    "bins": ("d3/d3-array", "bec0354560f0c07feabd912cee518d3433cc5b80"),
    "precision": ("d3/d3-format", "932d0c18b5cb368f39b4a06182d57466539b9430"),
    "transparent": ("d3/d3-color", "f176ff11d69195a06dc478bd80c33d26411bf3c7"),
}


def oid(text):
    raw = text.encode("utf8")
    return sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest()


def source_pair(mirrors, name):
    repo, fixed = UPSTREAM[name]
    directory = mirrors / repo.split("/")[1]

    def git(*args):
        return subprocess.check_output(["git", "-C", str(directory), *args]).decode("utf8")

    parent = git("rev-parse", fixed+"^").strip()
    files = git("ls-tree","-r","--name-only",parent,"--","src").splitlines()
    changed = git("diff","--name-only",parent,fixed,"--","src").splitlines()
    require(set(changed) <= set(files), "Unexpected module addition")
    queue = list(files) if repo != "d3/d3-array" else (
        ["src/median.js","src/quantile.js","src/mean.js","src/variance.js"] if name=="rank" else
        ["src/bin.js","src/threshold/freedmanDiaconis.js","src/threshold/scott.js"])
    before, after, blobs = {}, {}, {}
    while queue:
        path = queue.pop()
        if path in before:
            continue
        require(path in files and PurePosixPath(path).suffix==".js", "Unexpected import: "+path)
        for rev, dest in ((parent,before),(fixed,after)):
            if dest is after and path not in changed:
                continue
            raw = git("cat-file","blob",rev+":"+path)
            dest[path] = raw
            for dep in re.findall(r"""from\s+["'](\.[^"']+)["']""", raw):
                target = posixpath.normpath(posixpath.join(posixpath.dirname(path), dep))
                queue.append(target if target.endswith(".js") else target+".js")
    require(set(after)==set(changed), "Fix not covered by module closure")
    notice = git("cat-file","blob",parent+":LICENSE")
    for rev, group in ((parent,before),(fixed,after)):
        blobs[rev] = {p:git("rev-parse",rev+":"+p).strip() for p in group}
        require(blobs[rev]=={p:oid(raw) for p,raw in group.items()}, "Bad source bytes")
    return dict(id=name,repo=repo,parent=parent,fix=fixed,license=notice,
                licenseBlob=git("rev-parse",parent+":LICENSE").strip(),blobs=blobs,before=before,after=after)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mirrors",type=Path)
    parser.add_argument("--export",type=Path)
    options = parser.parse_args()
    for name in UPSTREAM:
        pair = source_pair(options.mirrors,name)
        path = (options.export or BASE) / (name+".json")
        if options.export:
            with path.open("x",encoding="utf8",newline="\n") as f:
                json.dump(pair, f, sort_keys=True, indent=2, ensure_ascii=False)
                f.write("\n")
        require(read(path)==pair, "Snapshot differs from mirror")
        print(name,pair["parent"],len(pair["before"]),list(pair["after"]))
