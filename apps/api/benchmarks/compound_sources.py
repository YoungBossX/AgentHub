"""Read all regular tracked blobs without checking out or invoking repository code."""
import argparse
import csv
from io import StringIO
from pathlib import Path
import re
import subprocess

from benchmarks.coding_eval import API, digest, read, require
from benchmarks.history_sources import oid
from benchmarks.multilingual_eval import write

BASE = API/"evals/coding-v5"
PINS = {
    "array": "24c015e4d894ee44af6cf6a2cc9e300b1885b0d9",
    "format": "36eed1a337bac2e38b5b4d70cf7cb127f5de554f",
    "color": "67b05a924a85e79016254dbbd5ddccc46f51edc6",
}
CSV = "test/data/athletes.csv"
TREE_KEY = "1f8146d7b713470f072fa7e16fdad2a16154cc59c5d728958f456aa9413555b2"


def rebuild(root):
    result = {}
    for name, commit in PINS.items():
        command = ["git", "--no-replace-objects", "-C", str(root/("d3-"+name))]
        listing = subprocess.check_output(command + ["ls-tree", "-r", commit]).decode().splitlines()
        index = {}
        for line in listing:
            meta, path = line.split("\t")
            mode, kind, key = meta.split()
            require(mode == "100644" and kind == "blob" and re.fullmatch(r"[a-zA-Z0-9._%/-]+", path)
                    and not set(path.lower().split("/")) & {"", ".", "..", ".git", "node_modules", "secrets"}
                    and not any(p.startswith(".env") for p in path.lower().split("/")), "Unsupported tree entry")
            index[path] = key
        raw = subprocess.check_output(command + ["cat-file", "--batch"],
                                      input="".join(k+"\n" for k in index.values()).encode())
        contents = {}
        pos = 0
        for path, key in index.items():
            end = raw.index(b"\n", pos)
            size = int(raw[pos:end].split()[-1])
            pos = end + size + 2
            text = raw[end+1:pos-1].decode()
            require(oid(text) == key, "Blob mismatch")
            if path == CSV:
                heights = sorted(row["height"] for row in csv.DictReader(StringIO(text)) if row["height"])
                require(all(re.fullmatch(r"\d+(?:\.\d+)?", h) for h in heights), "Unexpected height")
                text = "height\n" + "".join(h+"\n" for h in heights)
            contents[path] = text
        result[name] = dict(commit=commit, blobs=index, files=contents)
    return result


def trees():
    data = read(BASE/"trees.json")
    require(digest(data) == TREE_KEY and set(data) == set(PINS), "Changed repository snapshots")
    for name, tree in data.items():
        files = tree["files"]
        require(tree["commit"] == PINS[name] and files.keys() == tree["blobs"].keys()
                and {"LICENSE", "package.json", "src/index.js"} <= files.keys(), "Incomplete tree")
        require(all(oid(v) == tree["blobs"][p] for p, v in files.items() if p != CSV), "Bad blob")
    return {repo: tree["files"] for repo, tree in data.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mirrors", type=Path)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    data = rebuild(args.mirrors)
    if args.export:
        write(args.export, data)
    else:
        trees()
        require(data == read(BASE/"trees.json"), "Mirror drift")
    print(digest(data), {name: len(t["files"]) for name, t in data.items()})
