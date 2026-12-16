"""Explicit opt-in. A fresh database and Git root per paired candidate."""
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
from threading import Lock
from time import monotonic

import pytest
from sqlmodel import select

from app.adaptive_scheduling import SchedulePreview, recommend
from app.custom_agents import save_custom_agent
from app.models import Message, Session
from benchmarks.delivery_metrics import compare, summarize
from benchmarks.verify_delivery import check_cell
from delivery_comparison import CODEX, CLAUDE, run_delivery
from test_custom_agents import value
from test_group_auto_execution import group_runtime
from test_parallel_bot_groups import prepare

ARMS = ("single", "serial", "adaptive")
ORDERS = tuple(tuple(ARMS[i] for i in order) for order in (
    (0, 1, 2), (2, 1, 0), (1, 2, 0), (0, 2, 1), (2, 0, 1), (1, 0, 2)))
CASES = (
    ("修改演示应用主按钮文案和焦点样式", "Continue", "Explore workspace",
     ".primary-action:focus-visible { outline: 3px solid #075985; outline-offset: 4px; }"),
    ("修改演示应用状态文案和提示颜色", "Ready for adapter changes", "All systems ready",
     ".status-row { color: #166534; font-weight: 700; }"),
    ("修改演示应用发布说明卡片，样式依赖新增的类名",
     '<p className="slot-label">Login page target</p>',
     '<section className="release-note" aria-label="Release notes"><h2>Release 2</h2><p>Offline mode is ready.</p></section>',
     ".release-note { padding: 16px; background: #ecfeff; }\n.release-note h2 { margin: 0; font-size: 18px; }"),
    ("修改演示应用清单计数徽标，样式依赖新增的类名",
     '<ul className="demo-checklist" aria-label="Demo targets">',
     '<output className="step-count" aria-label="Total steps">{checklistItems.length} steps</output>\n'
     '          <ul className="demo-checklist" aria-label="Demo targets">',
     ".step-count { display: inline-flex; padding: 4px 10px; border-radius: 20px; }\n"
     ".step-count { background: #e0e7ff; color: #3730a3; }"),
    ("修改演示应用，独立分工 App.tsx 折叠说明与 styles.css 窄屏布局",
     '<p className="slot-label">Login page target</p>',
     '<details><summary>Workspace tips</summary><ul><li>Open a task</li><li>Review its diff</li></ul></details>',
     "@media (max-width: 480px) {\n  .demo-shell { padding: 12px; }\n"
     "  .workspace-panel { grid-template-columns: 1fr; gap: 12px; padding: 16px; }\n}"),
    ("修改演示应用，独立分工 App.tsx 清单进度与 styles.css 键盘焦点样式",
     '<p className="slot-label">Login page target</p>',
     '<label htmlFor="steps">Steps completed</label>\n'
     '            <progress id="steps" max={checklistItems.length} value={1} />',
     ".primary-action:focus-visible { outline: 3px solid #6d28d9; outline-offset: 5px; }\n"
     "@media (forced-colors: active) {\n  .primary-action:focus-visible { outline-color: Highlight; }\n}"),
)
EXPECTED = ("single", "single", "serial", "serial", "parallel", "parallel")


def instructions(index, writer):
    _, old, new, css = CASES[index]
    common = ("Edit only the assigned Demo files. No Git, tests, network, installs or other changes. "
              "Preserve all other bytes and indentation. Copy literally, do not reformat. Report briefly.\n")
    tsx = f"apps/demo/src/App.tsx: replace exactly one occurrence of\n{old}\nwith exactly\n{new}\n"
    if index in (2, 3):
        tag = "section" if index == 2 else "output"
        name = "release-note" if index == 2 else "step-count"
        css = css.replace(name, "CLASS")
        common_css = (f"Read the new {tag} element in apps/demo/src/App.tsx. "
                      "Substitute its actual className for CLASS in the following CSS. "
                      "If it is absent, stop without editing.\n")
    else:
        common_css = ""
    style = common_css + "Append this exact block to apps/demo/src/styles.css, with line breaks as shown:\n" + css
    return common + (tsx + style if writer == "single" else
                     tsx + "Do not edit CSS." if writer == "alpha" else style + "\nDo not edit App.tsx.")


def select_plan(db, index, arm):
    session = db.exec(select(Session)).one()
    bots = {}
    for name in ("alpha", "bravo"):
        config = {} if name == "alpha" else {"provider_id": "local-claude-code-cli", "tool_policy": "claude_file_edit"}
        bots[name] = value(mention_alias=name, display_name=name.title(), system_prompt="Demo writer", **config)
    profiles = {name: save_custom_agent(db, workspace_id=session.workspace_id, value=bot)
                for name, bot in bots.items()}
    bindings = {name: {"profileId": bot.id, "mode": "frontend"} for name, bot in profiles.items()}
    body = CASES[index][0]
    lead = "bravo" if index % 2 else "alpha"
    aliases = [lead] if arm == "single" else ["alpha", "bravo"]
    mode, preview_ms = arm, 0
    if arm == "adaptive":
        order = ["bravo", "alpha"] if index == 1 else ["alpha", "bravo"]
        request = SchedulePreview(contentMd=" ".join("@" + n for n in order) + " " + body, botBindings=bindings)
        start = monotonic()
        decision = recommend(db, session, request)
        preview_ms = round(1000 * (monotonic() - start), 3)
        mode, aliases = decision["mode"], decision["aliases"]
        if mode != EXPECTED[index] or aliases != ([lead] if mode == "single" else ["alpha", "bravo"]):
            raise ValueError("Unexpected preview, stop before provider invocation")
    from dataclasses import replace
    for name in aliases:
        prompt = instructions(index, "single" if mode == "single" else name)
        save_custom_agent(db, workspace_id=session.workspace_id, profile_id=bindings[name]["profileId"],
                          value=replace(bots[name], system_prompt=prompt))
    if arm == "adaptive" and recommend(db, session, request) != decision:
        raise ValueError("Assignments invalidated schedule")
    context = {"_botMode": "direct" if mode == "single" else "coordinated",
               "botBindings": {n: bindings[n] for n in aliases}}
    if mode == "parallel":
        context["parallelGroup"] = True
    msg = Message(session_id=session.id, sender_type="user",
                  content_md=" ".join("@" + n for n in aliases) + " " + body,
                  context_json=json.dumps(context))
    return msg, mode, CLAUDE if aliases[0] == "bravo" else CODEX, preview_ms


@pytest.mark.skipif(os.getenv("AGENTHUB_ADAPTIVE_TRIAL") not in {"fixture", "native"}, reason="operator only")
def test_adaptive_matrix(tmp_path_factory, monkeypatch):
    root = tmp_path_factory.getbasetemp().parent
    assert root.name.startswith("agenthub-pytest-api.")
    native = os.environ["AGENTHUB_ADAPTIVE_TRIAL"] == "native"
    if native and os.getenv("AGENTHUB_ADAPTIVE_LIMIT") != "14":
        pytest.fail("Missing per-provider authorization")
    lock = Lock()
    counts = Counter()
    databases = root / "comparison-databases"
    databases.mkdir(mode=0o700)
    rows, receipts = [], []
    frozen = {p.name: sha256(p.read_bytes()).hexdigest() for p in (
        Path(__file__), Path(__file__).with_name("delivery_comparison.py"),
        Path(__file__).parents[1] / "app/adaptive_scheduling.py")}
    print("BATCH", root, frozen, flush=True)
    for index, order in enumerate(ORDERS):
        for arm in order:
            label = f"{index+1}-{arm}"
            def reserve(provider):
                with lock:
                    if provider not in (CODEX, CLAUDE) or counts[provider] >= 14:
                        raise RuntimeError("Batch quota exhausted")
                    counts[provider] += 1
                    with (root / "launches.ndjson").open("a", encoding="utf8") as log:
                        print(json.dumps([label, provider, counts[provider]]), file=log)

            cell = databases / label
            cell.mkdir(mode=0o700)
            fixture = group_runtime(cell, root / ("demo-" + label))
            db, source = next(fixture)
            try:
                repo = prepare(source)
                msg, mode, lead, preview_ms = select_plan(db, index, arm)
                with monkeypatch.context() as patch:
                    row = run_delivery(db, repo, patch, index, mode, native, msg, lead, CASES[index][1:], reserve)
                row.update(mode=arm, execution=mode, previewMs=preview_ms, elapsedMs=round(row["elapsedMs"] + preview_ms))
            finally:
                fixture.close()
            rows.append(row)
            with (root / "comparison.ndjson").open("a", encoding="utf8") as log:
                print(json.dumps(row, sort_keys=True), file=log)
            print("CELL", label, mode, row["passed"], row["elapsedMs"], row["tokens"], row["errors"], flush=True)
            receipts.append(check_cell(root, row, execution=mode))
            if not native:
                assert row["passed"], row
    assert len({row["tree"] for row in rows}) == 1
    data = dict(rows=rows, sourceDigests=frozen, receipts=receipts, launches=dict(counts),
                groups=summarize(rows), comparisons={arm: compare(rows, arm, "adaptive") for arm in ARMS[:2]})
    with (root / "comparison.json").open("x", encoding="utf8") as out:
        json.dump(data, out, indent=2, sort_keys=True)
    print(json.dumps(data["groups"]), flush=True)
