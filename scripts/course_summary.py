"""Build the course summary from completed investigation artifacts."""
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
RUNS = ["course-rui-wang", "course-lu-chen", "course-kai-yu", "kai-yu-extension", "external-danqi-chen"]
NAMES = ["王瑞", "陈露", "俞凯", "俞凯（补充样本）", "Danqi Chen"]
COUNTS = ["retrieved", "admitted", "fulltext", "located", "positive", "identity_confirmed", "positive_with_confirmed_author"]


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def summarize():
    rows = []
    for folder, name in zip(RUNS, NAMES):
        base = ROOT / "runs" / folder
        revisions = sorted(base.glob("R-*-coverage.json"), key=lambda p: p.stat().st_mtime_ns)
        rev = revisions[-1].name.removesuffix("-coverage.json") if revisions else ""
        stats = read(revisions[-1] if revisions else base / "coverage.json")
        cases = [dict(target=p["target"]["title"], citing=p["citing"]["title"], role=role,
                      **entry["verdict"], evidence=entry["evidence"])
                 for p in read(base / (f"{rev}-evidence.json" if rev else "evidence.json"))["pairs"]
                 for role, entry in p["approved"].items()]
        rows.append({"folder": folder, "name": name, "report": f"{rev}.html" if rev else "report.html",
                     "counts": {k: sum(v[k] for v in stats["by_work"]) for k in COUNTS},
                     "publication_records": stats["publication_records"], "representatives": stats["representatives"],
                     "checks": read(base / (f"{rev}-check.json" if rev else "report-check.json")), "cases": cases})
    return rows


def acceptance(rows):
    table = ["| 调查对象 | 运行目录 | 候选 | 纳入 | 全文 | 定位 | 正向 | 核实知名署名 | 正向并有核实署名 |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row in rows:
        table.append(f'| {row["name"]} | [{row["folder"]}](../runs/{row["folder"]}/{row["report"]}) | '
                     + " | ".join(str(row["counts"][k]) for k in COUNTS) + " |")
    return """# 课程验收与真实运行

各行使用该运行的最后一份报告。候选是逐篇直接被引检索条目之和，覆盖分母是纳入的论文配对数。知名署名按具有身份结论的后续作品计数。俞凯补查与首轮共享代表作，统计分别列出。

""" + "\n".join(table) + """

## 四项最低标准

| 要求 | 结果 | 证据入口 |
| --- | --- | --- |
| 真实端到端 | 三位授课老师各完成真实数据与真实模型调查。另完成俞凯补充样本及普林斯顿学者小样本。 | 上表及各运行的 catalog.json、models.json |
| 原文可回查 | 报告中的裁决、引文短句、版本、位置和原始快照逐项通过离线程序检查。证据解释另做人工抽核。 | report-check.json、R-*-check.json |
| 证据驱动决策 | FELLE 的组引触发扩读，最终裁决限定为背景性讨论。首轮调查另记录了自动核验 Björn Schuller 的官方来源。 | kai-yu-extension 事件 44 至 49，course-kai-yu 事件 127 至 141 |
| 原始结果与局限 | 保留原始 HTML、证据、动作输出、失败和原始裁决。定向模型复核与追加公开来源各自记录修订。 | original/、snapshots/、actions.json、revisions.json |

## 实现、验证和限制

| 范围 | 文件与验证 |
| --- | --- |
| 消歧、代表作、直接被引与去重 | catalog.py。四位学者真实运行。测试覆盖同名、机构冲突、合并版本和引文方向。 |
| 双路并行调查 | controller.py、fulltext.py、identity.py。真实全文、官方材料及动作回放。 |
| 证据和两级验收 | verify.py、prompts.py。真实裁决与定向复核。测试覆盖组引、缺全文、缺定位、快照失效和身份冲突。 |
| 模型配置 | llm.py。真实运行用 MiniMax 兼容接口。测试覆盖 429、非法 JSON 和参数校验。DeepSeek 凭据返回 401。OpenAI 和自托管兼容接口未做真实调用。 |
| 检查点和局部修订 | state.py 与 CLI。固定样例验证中断登记、重复动作、步数预算、反馈和定向复核。完整真实调查的发布和回查使用 SQLite 与原始快照。 |
| 证据表与 HTML | report.py。自动拒绝篡改后的报告。每轮真实调查保留覆盖、失败和原始输出。 |
| 通用性 | 用独立配置新增 Danqi Chen，并使用同一个入口、工具、Prompt 和验收过程。 |

早期运行中，模型曾将组引、对同类方法的概括或指标排名计入明确赞扬，修订后按各段原文重新判定。全文下载限制、作者聚类混杂、PDF 栏序及作者机构缺失均影响覆盖。研究词、可访问性及被引量影响样本构成，由此得到的计数适用于本次抽样。课程运行未测量语义分类准确率，也未开展消融实验。

## 现场回放

- F5R-TTS 第 2 个 PDF 页面引用标记 [7] 说明以 F5-TTS 为骨干。证据 E-0b9f808544a7e474c842，任务 T-dce698b3e271a494bb65。缺少该段时，引文用途应保留为未知。
- FELLE 的组引触发扩读。任务 T-a8f808184c34a40e152d 含中间证据、工具结果和最终收窄裁决。
- WebAgent 引用 WebSRC 的正文位于第 6 个 PDF 页面，文中指向附录 E 实验。证据 E-349bfa83b68545c5b460。

逐段核对的正向结论为 WebAgent 复用 WebSRC，F5R-TTS 采用 F5-TTS 骨干，ZipVoice 消融实验采用 F5-TTS 的文本细化，以及 FlowSE 针对 F5-TTS 的具体正面表述。ZipVoice 的原文也说明平均上采样方案表现更好。FlowSE 的表述出现在相关工作，影响类别保留为背景引用下的具体正面评价。ZipVoice 的第 9 位作者 Daniel Povey 由 ISCA 公开程序册第 36 页核实 IEEE Fellow 和小米的机构关联。该官方材料由人工追加，最终正文用途仍归于论文团队。

原文入口 [WebAgent](https://arxiv.org/pdf/2307.12856#page=6)、[F5R-TTS](https://arxiv.org/pdf/2504.02407#page=2)、[ZipVoice](https://arxiv.org/pdf/2506.13053#page=6)、[FlowSE](https://arxiv.org/pdf/2505.19476#page=2)、[ISCA 程序册](https://www.isca-archive.org/interspeech_2023/intro.pdf#page=36)。
"""


def main():
    rows = summarize()
    (ROOT / "_build").mkdir(exist_ok=True)
    (ROOT / "output").mkdir(exist_ok=True)
    (ROOT / "_build/course-data.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    (ROOT / "output/验收说明.md").write_text(acceptance(rows), encoding="utf-8")
    folder = ROOT / "runs/kai-yu-extension"
    tasks = {"T-dce698b3e271a494bb65", "T-a8f808184c34a40e152d", "T-dd8bdd9fd7a6ca54b2de"}
    events = [e for e in read(folder / "events.json") if e["task"] in tasks]
    actions = [a for a in read(folder / "actions.json") if a["task"] in tasks]
    replay = {"run": folder.name, "tasks": sorted(tasks), "events": events, "actions": actions}
    (ROOT / "output/课堂案例回放.json").write_text(json.dumps(replay, ensure_ascii=False, indent=2), encoding="utf-8")
    with ZipFile(ROOT / "output/citation-audit-source.zip", "w", ZIP_DEFLATED) as archive:
        for filename in (".env.example", ".gitignore", "README.md", "requirements.txt", "requirements-dev.txt"):
            archive.write(ROOT / filename, filename)
        for pattern in ("citation_audit/*.py", "configs/*.json", "tests/*.py", "scripts/*.py", "scripts/*.mjs"):
            for file in sorted(ROOT.glob(pattern)):
                archive.write(file, file.relative_to(ROOT))


if __name__ == "__main__":
    main()
