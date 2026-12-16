"""Offline calibration against both upstream revisions outside candidate repositories."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
import tempfile

from app.automatic_validation import capture_validation_source
from benchmarks.coding_grader import grade
from benchmarks.history_eval import API, PREFIX, VERSION, catalog, destination, digest, require
from repo_controls import write
from test_group_auto_execution import group_runtime
from test_parallel_bot_groups import git, prepare


def grader_policy():
    paths = (Path(__file__), API/"benchmarks/history_eval.py", API/"benchmarks/history_sources.py",
             API/"benchmarks/coding_grader.py", API.parents[1]/"scripts/coding-eval-check.mjs")
    return digest([p.read_text(encoding="utf8") for p in paths])


def apply_sources(root, files):
    for name,raw in files.items():
        target = root / destination(name)
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(raw.encode("utf8"))


@contextmanager
def workspace(folder, case):
    folder.mkdir()
    runtime = group_runtime(folder,folder/"demo")
    db,source = next(runtime)
    try:
        root = prepare(source)
        apply_sources(root,case["before"])
        (root/PREFIX/"LICENSE").write_bytes(case["license"].encode("utf8"))
        git(root,"add","apps/demo")
        git(root,"commit","-qm","Library snapshot")
        yield db,root
    finally:
        runtime.close()


def assess(root, case):
    # Capture bounded inputs and add the driver only in a separate, trusted copy.
    snapshot, source = capture_validation_source(root)
    with tempfile.TemporaryDirectory(prefix="agenthub-history-") as temp:
        copy = Path(temp).resolve()
        for name,raw in source.items():
            target = copy/name
            target.parent.mkdir(exist_ok=True,parents=True)
            target.write_bytes(raw)
        for name in ("package.json","pnpm-workspace.yaml","pnpm-lock.yaml"):
            (copy/name).write_bytes((root/name).read_bytes())
        src = copy/"apps/demo/src"
        (src/"history-probe.js").write_text(case["probe"]+"\nwindow.codingRules = [probe,probe]\n",encoding="utf8")
        with (src/"main.tsx").open("ab") as entry:
            entry.write(b'\nimport "./history-probe.js"\n')
        vectors = [[x,y] for _,x,y in case["checks"]]
        result = grade(copy,[dict(tests=vectors[:6]),dict(tests=vectors[6:])])
    require(snapshot==capture_validation_source(root)[0], "Candidate changed during grading")
    return dict(checks=[c for group in result["checks"] for c in group],
                build=result["build"] and not result["blocked"], browser=result["browser"],
                profile=result["policyDigest"], stages=result["stages"], candidate=snapshot["sourceFingerprint"])


def calibrate(output,case):
    folder = output/case["id"]
    with workspace(folder,case) as (_,root):
        tree = git(root,"rev-parse","HEAD^{tree}")
        before = assess(root,case)
        apply_sources(root,case["after"])
        after = assess(root,case)
        row = dict(id=case["id"],tree=tree,before=before,after=after)
        write(folder/"control.json",row)
        print("CONTROL",case["id"],before["stages"],before["checks"],after["stages"],after["checks"],flush=True)
        require(before["build"] and after["build"] and before["profile"]==after["profile"]
                and before["browser"]==after["browser"],"Broken build or changed grader")
        require(len(before["checks"])==len(after["checks"])==12 and not all(before["checks"])
                and all(after["checks"]), "Bad reproduction: "+case["id"])
        return row


def test_controls(tmp_path_factory):
    output = tmp_path_factory.getbasetemp().parent
    tasks,key = catalog()
    signature = grader_policy()
    print("CONTROLS",output,flush=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(lambda c:calibrate(output,c),tasks))
    require(grader_policy()==signature and catalog()[1]==key,"Protocol drift")
    write(output/"controls.json",dict(version=VERSION,digest=key,policy=signature,rows=rows))
