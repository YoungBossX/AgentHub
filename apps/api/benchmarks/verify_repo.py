"""Read-only coding-v2 verifier. Recompute gates rather than trusting model prose."""
import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from statistics import median
import subprocess

from benchmarks.repo_eval import (ARCHIVE, PROVIDERS, VERSION, catalog, cells, digest, expected, feedback,
                                  passed, paths, read, repair_roles, require)
from benchmarks.verify_delivery import usage


def summarize(rows):
    result = {}
    for name in ("single", "team"):
        group = [r for r in rows if (len(r["roles"])==2) == (name=="team")]
        first = sum(r["first"] for r in group)
        final = sum(r["final"] for r in group)
        repairs = sum(len(r["attempts"])==2 for r in group)
        attempts = [a for r in group for a in r["attempts"]]
        tokens = [c["tokens"] for a in attempts for c in a["records"]]
        total = sum(tokens) if None not in tokens else None
        result[name] = dict(assigned=len(group), first=first, final=final, repairs=repairs, recovered=final-first,
                            recoveryRate=(final-first)/repairs if repairs else None,
                            launches=len(tokens), metered=sum(n is not None for n in tokens), tokens=total,
                            tokensPerSuccess=round(total/final,2) if final and total is not None else None,
                            firstDispatchMedianMs=median(r["attempts"][0]["dispatchMs"] for r in group),
                            interventions=sum(a["interventions"] for a in attempts))
    return result


def verify_row(row, task, roles, control, source, counts):
    require(row["source"] == source and row["id"] == task["id"] and row["roles"] == roles, "Mismatched cell")
    require(row["tree"] == control["tree"], "Starter tree changed")
    attempts = row["attempts"]
    require(1 <= len(attempts) <= 2, "Unexpected number of attempts")
    first = attempts[0]
    follow = repair_roles(task, first)
    require(len(attempts)==1+int(bool(follow)), "Missing or unauthorized follow-up")
    require(row["first"] == passed(task,first) and row["final"] == passed(task,attempts[-1]), "Wrong score")
    previous = None
    for number,a in enumerate(attempts,1):
        members = list(roles) if number==1 else follow
        require(a["round"]==number and a["feedback"]==("" if number==1 else feedback(task,first)), "Bad feedback")
        records = a["records"]
        require([r["role"] for r in records]==members, "Role mismatch")
        require(all(type(a[k]) is int and a[k]>=0 for k in ("dispatchMs","validationMs","interventions")),
                "Invalid timing or interventions")
        for r in records:
            provider = roles[r["role"]]
            counts[provider] += 1
            require(r["source"]==source and r["provider"]==r["adapter"]==provider
                    and r["number"]==counts[provider]<=12 and r["round"]==number, "Inconsistent launch")
            require((previous is None or previous==r["pre"]) and len(r["post"])==len(r["pre"])==64,
                    "Broken handoff")
            previous = r["post"]
            require(r["tokens"]==usage(provider,r["usage"]) and (source=="native" or r["tokens"] is None),
                    "Missing or inconsistent usage")
            if a["scope"]:
                require(r["changes"] and set(r["changes"])<=set(paths(task)[r["role"]]), "Out of scope")
                if number==1:
                    require(set(r["changes"])==set(paths(task)[r["role"]]), "Partial patch")
        eligible = (a["scope"] and a["groupComplete"] and not a["interventions"]
                    and all(r["state"]=="completed" and r["diff"] and not r["error"] for r in records))
        require(eligible==a["eligible"], "Mismatched execution")
        require(len(a["failed"])==len(set(a["failed"])) and set(a["failed"])<=set(expected(task)),
                "Invalid check identifiers")
        if a["build"]:
            require(eligible and a["count"]==len(expected(task)), "Incomplete validation")
            expected_stages = ["passed"]*3
            if "contract" in task and a["failed"]:
                expected_stages[-1] = "failed"
            require(a["stages"]==expected_stages, "Invalid validation stages")
            require(all(a[k]==control["reference"][k] for k in ("profile","browser")), "Changed grader")


def check_qualification(controls, smoke):
    tasks,key = catalog()
    require(controls["version"]==VERSION and controls["digest"]==smoke["digest"]==key, "Dataset mismatch")
    require(smoke["source"]=="fixture", "Simulation mismatch")
    by_id = {}
    for task,ctl in zip(tasks,controls["rows"],strict=True):
        bad,good = ctl["starter"],ctl["reference"]
        require(ctl["id"]==task["id"] and bad["count"]==good["count"]==len(expected(task))
                and bad["failed"] and not good["failed"] and good["build"], "Invalid calibration")
        by_id[task["id"]] = (task,ctl)
    plan = cells(tasks)
    counts = Counter()
    for pos,row in zip((0,8,9),smoke["rows"],strict=True):
        name,roles = plan[pos]
        task,ctl = by_id[name]
        verify_row(row,task,roles,ctl,"fixture",counts)
        require(row["final"] and row["first"]==(pos!=0),"Simulation did not exercise recovery")
    return plan,by_id


def verify(batch, controls, smoke):
    plan,by_id = check_qualification(controls,smoke)
    require(batch["version"]==VERSION and batch["digest"]==controls["digest"]
            and smoke["policy"]==batch["policy"],"Batch mismatch")
    counts = Counter()
    for (name,roles),row in zip(plan,batch["rows"],strict=True):
        task,ctl = by_id[name]
        verify_row(row,task,roles,ctl,"native",counts)
    require(dict(counts)==batch["launches"], "Batch budget mismatch")
    return dict(launches=dict(counts),groups=summarize(batch["rows"]))


def verify_local(root, row):
    repo = root / "demo"
    def git(*args):
        return subprocess.check_output(["git",*args],cwd=repo,text=True).strip()

    require(read(root/"result.json")==row and git("rev-parse","HEAD^{tree}")==row["tree"], "Wrong local cell")
    calls = [r for a in row["attempts"] for r in a["records"]]
    require(len(list(root.glob("launch-*.json")))==len(calls), "Extra launch")
    with closing(sqlite3.connect((root/"runtime.sqlite3").resolve().as_uri()+"?mode=ro",uri=True)) as db:
        require(db.execute("pragma quick_check").fetchone()==("ok",), "Invalid database")
        messages = db.execute("select count(*) from message where sender_type='user'").fetchone()[0]
        approvals = db.execute("select count(*) from taskrunevent where event_type='approval.requested'").fetchone()[0]
        require(messages-len(row["attempts"])+approvals==row["attempts"][-1]["interventions"],"Extra intervention")
        records = db.execute("select r.id,r.state,r.error_code,r.metrics_json,r.worktree_path,t.plan_json "
                             "from taskrun r join task t on t.id=r.task_id order by r.created_at").fetchall()
        for r, (rid,state,error,raw,workspace,plan) in zip(calls,records,strict=True):
            launch = read(root/f'launch-{r["round"]}-{r["role"]}.json')
            require(launch=={k:r[k] for k in ("provider","number","round","role","source","pre")},"Invalid launch log")
            require(Path(workspace).resolve()==repo.resolve() and state==r["state"] and error==r["error"],
                    "Task state mismatch")
            metrics = json.loads(raw)
            require(metrics["adapterType"]==r["provider"] and not metrics.get("retryOfRunId")
                    and json.loads(plan)["targetId"]=="demo-"+r["role"],"Unexpected adapter or target")
            report = metrics.get("providerUsage") or {}
            require(usage(r["provider"],report)==r["tokens"] and all(report.get(k)==v for k,v in r["usage"].items()),
                    "Usage mismatch")
            count = db.execute("select count(*) from artifact where artifact_type='diff' and task_run_id=?",(rid,)).fetchone()[0]
            require(bool(count)==r["diff"],"Diff artifact mismatch")
    for number,a in enumerate(row["attempts"],1):
        delivered = read(root/f"delivery-{number}.json")
        require(read(root/f"attempt-{number}.json")==a and delivered=={k:a[k] for k in
                ("round","records","dispatchMs","eligible","scope","groupComplete","interventions","feedback")},
                "Attempt log mismatch")
    current = {k:"untracked" for k in git("ls-files","--others").splitlines()}
    for name in git("ls-files").splitlines():
        p = repo/name
        require(not p.is_symlink() and p.resolve().is_relative_to(repo.resolve()),"Linked content")
        if p.is_file():
            current[name] = sha256(p.read_bytes()).hexdigest()
    require(digest(current)==calls[-1]["post"],"Source changed since grading")


def audit(path, controls_path, smoke_path):
    batch = read(path / "native.json" if path.is_dir() else path)
    result = verify(batch,read(controls_path),read(smoke_path))
    if path.is_dir():
        plan = read(path/"plan.json")
        require(plan["digest"]==batch["digest"] and plan["policy"]==batch["policy"]
                and plan["cells"]==[[r["id"],r["roles"]] for r in batch["rows"]],"Plan changed")
        require(len(list(path.glob("*/launch-*.json")))==sum(result["launches"].values()),"Unaccounted launch")
        for pos,row in enumerate(batch["rows"],1):
            verify_local(path/f'{pos:02}-{row["id"]}',row)
    return batch,result

def markdown(batch,report):
    tasks,key = catalog()
    titles = {t["id"]:t["title"] for t in tasks}
    names = {"codex":"Codex","claude_code":"Claude Code"}
    lines = ["# coding-v2 仓库级任务结果", "",
             "| 组别 | 首次通过 | 最终通过 | 修复成功 / 触发修复 | CLI 调用 | 用量覆盖 | 总 Token | 每成功单元 Token |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for group,label in (("single","单 Bot 配对"),("team","前后端协作")):
        g = report["groups"][group]
        repair = f"{g['recovered']}/{g['repairs']}" if g["repairs"] else "未触发"
        total = f"{g['tokens']:,}" if g["tokens"] is not None else "未知"
        cost = f"{g['tokensPerSuccess']:,}" if g["tokensPerSuccess"] is not None else "未知"
        lines.append(f"| {label} | {g['first']}/{g['assigned']} | {g['final']}/{g['assigned']} | {repair} | "
                     f"{g['launches']} | {g['metered']}/{g['launches']} | {total} | {cost} |")
    lines += ["", "## 逐轮记录", "",
              "| 任务 | 执行者 | 轮次 | 交付结果 | 通过检查 | 派发至结束（秒） | 验收（秒） | Token |",
              "| --- | --- | --- | --- | ---: | ---: | ---: | ---: |"]
    failures = []
    for row in batch["rows"]:
        title = titles[row["id"]]
        for a in row["attempts"]:
            executors = "、".join(("后端 " if r["role"]=="backend" else "前端 " if len(row["roles"])>1 else "")
                                  +names[r["provider"]] for r in a["records"])
            passed_round = row["first"] if a["round"]==1 else row["final"]
            status = ("通过" if passed_round else "执行或越界失败" if not a["eligible"]
                      else "构建或验收异常" if not a["build"] else "行为失败")
            tokens = [r["tokens"] for r in a["records"]]
            usage_text = "未知" if None in tokens else f"{sum(tokens):,}"
            grades = f"{a['count']-len(a['failed'])}/{a['count']}" if a["count"] else "无结果"
            lines.append(f"| {title} | {executors} | {a['round']} | {status} | {grades} | "
                         f"{a['dispatchMs']/1000:.2f} | {a['validationMs']/1000:.2f} | {usage_text} |")
            if a["failed"]:
                failures.append(f"- {title} · {executors} · 第 {a['round']} 轮 · " + "、".join(a["failed"]))
    if failures:
        lines += ["","## 失败检查","",*failures]
    lines += ["","同一跨模块需求由两种 CLI 各做一次。两道联调题各由两位 Bot 共同交付一次，每组单独计分。",
              "用量含失败与修复。两种 CLI 缓存口径不同，合计仅表示所报告的用量，不能推算账单。",
              "未触发修复时，修复成功率未知。派发与独立验收分开计时。","",f"题集摘要 `{key}`"]
    return "\n".join(lines)+"\n"


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path",type=Path,nargs="?",default=ARCHIVE/"native.json")
    parser.add_argument("--markdown",action="store_true")
    args = parser.parse_args()
    batch,result = audit(args.path,ARCHIVE/"controls.json",ARCHIVE/"qualified.json")
    print(markdown(batch,result) if args.markdown else json.dumps(result,indent=2),end="\n" if not args.markdown else "")
