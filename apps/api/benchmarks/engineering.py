"""Frozen crossover design. CLI-free generation, checks and policy replay."""
from pathlib import Path

from benchmarks.coding_eval import API, PROVIDERS, digest, require
from benchmarks.compound_batch import instruction
from benchmarks.compound_eval import CONTROL_KEY, ROOT, audit, failed, inject, measure, score
from benchmarks.compound_trial import assignment

ARCHIVE = ROOT / "openspec/changes/agenthub-engineering-showcase"
# Pair the first fault of each task with the second fault of its successor
# within that repository. Each public defect site occurs once.
ISSUES = [
    ("排序与波动", "自定义比较器排序时缺测项跑到前面，样本方差偏低。保留一次性迭代器语义。"),
    ("均值与最大值", "按字段求均值时零读数丢失，自定义顺序定位最大记录时并列项没有选最早出现的一项。"),
    ("极值与分桶", "取最小值索引时并列项偏后，按自动阈值分桶时小数边界上的记录有时被分到左侧。"),
    ("刻度与排名", "小数区间反向生成的刻度与正向不对称，重复成绩的名次也没有共享同一最早位置。"),
    ("分组与单位", "非均匀数字分组没有循环。连续复用同一个自动单位格式器时，上次的单位还会污染后续输出。"),
    ("读数与小数点", "很小读数使用固定单位前缀时建议精度异常，按有效位显示的小数或百分数有时小数点错位。"),
    ("精度与本地化", "接近十的幂时有效位建议偏大，通用数字别名在本地化输出时没有按约定分组。"),
    ("模板与宽度", "格式模板重新序列化丢失了显式零精度，含后缀的补零输出可能超过指定宽度。"),
    ("复制与灰阶", "复制 Lab 颜色时完全透明的颜色变得不透明。灰色转到 HSL 后出现了可以参与插值的色相。"),
    ("端点与角度", "由 Lab 亮度端点转换的无彩色多出可插值的色度，反算螺旋色彩空间时偶尔出现负色相。"),
    ("周期与明暗", "等价负角度的 HSL 渲染不一致。螺旋色彩空间中，分数步或多步渐暗后无法按同样步长增亮还原。"),
    ("调色与透明度", "Lab 显式增亮零步没有保持原值。半透明颜色转换到螺旋色彩空间后透明度丢失。"),
]


def catalog():
    tasks, repos, data, _ = audit()
    cases = {}
    for i, (title, symptom) in enumerate(ISSUES):
        left = tasks[f"r{i+1:02}"]
        right = tasks[f"r{i//4*4+(i+1)%4+1:02}"]
        faults = [left["faults"][0], right["faults"][1]]
        require(left["repo"] == right["repo"] and faults[0]["path"] != faults[1]["path"], "Invalid pair")
        name = f"e{i+1:02}"
        cases[name] = dict(id=name, title=title, symptom=symptom, repo=left["repo"], faults=faults,
                           order=list(PROVIDERS if i % 2 == 0 else reversed(PROVIDERS)))
    require(len(cases) == 12, "Incomplete suite")
    return cases, repos, data["reference"]


def prompt(start, review):
    base = instruction(start)
    if review:
        base += ("\n当前源码已包含第一位开发者的候选修复。请独立复核题面和相关实现，存在遗漏或回归时直接修正。"
                 "若已满足要求，请保持文件不变并简述依据，不做格式化或无关修改。")
    return base


def policy():
    return digest([CONTROL_KEY, *(p.read_text(encoding="utf8") for p in (
        Path(__file__), API/"tests/engineering_worker.py", API/"benchmarks/engineering_batch.py",
        API/"benchmarks/compound_batch.py", API/"tests/multilingual_native.py", API/"tests/repo_trial.py"))])


def observations(reference, tree_list, repo):
    return [sorted([k, i] for k, i in failed(score(reference, item)))
            for item in measure(repo, tree_list)]


def qualify():
    cases, repos, refs = catalog()
    controls = {}
    for repo, clean in repos.items():
        jobs = [clean]
        group = [c for c in cases.values() if c["repo"] == repo]
        for c in group:
            a, b = c["faults"]
            jobs.extend([assignment(c, clean), inject(clean, [a]), inject(clean, [b])])
        ref, *results = observations(refs[repo], jobs, repo)
        require(not ref, "Reference failed")
        for i, case in enumerate(group):
            both, left, right = results[3*i:3*i+3]
            require(left and right and any(x not in right for x in left) and any(x not in left for x in right)
                    and both == sorted(left + [x for x in right if x not in left]), "Bad controls "+case["id"])
            controls[case["id"]] = dict(start=both, left=left, right=right)
    return dict(policy=policy(), cases=digest(cases), controls=controls)
