"""Publish the editorial review of the completed SJTU sample."""
import csv
import json
import sys
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from citation_audit.visuals import CHART_CSS, bars, funnel
OUT = ROOT / "output"
RUNS = [ROOT / "runs" / f"sjtu-large-20261211-{i}" for i in (1, 2, 3)]
ANALYSIS = {
    "W4392616472": ("人类式机器翻译提示", "原作把翻译过程拆成提示驱动的候选生成与选择。",
                    "后续文档级机器翻译论文复用了原作的提示模板，并加上检索得到的示例对。引文所指的 2023 年预印本与本报告登记的正式论文题名对应。证据范围是推理模板的复用。其余多处为背景介绍。"),
    "W2756978580": ("机器翻译的实例加权", "原作围绕神经机器翻译的领域适应，对训练实例进行加权。",
                    "已读样本多在领域适应的背景或方法脉络中引用该作。现有正文证据尚不能确认后续论文执行了同一套加权方法。另有全文与定位缺口，结论限于本轮材料。"),
    "W3121976951": ("WebSRC 的复用路径", "原作发布了面向网页结构阅读理解的问答数据集。",
                    "WebSRC 在本轮体现出两种主要用途。一类将它作为可比较的测试基准，包括 WebAgent、MarkupLM 和多模态网页导航工作。另一类将它作为数据来源，Web2Code 对已有问答数据进行清洗和再加工。证据支持资源复用及数据衍生。"),
    "W3170698273": ("ShadowGNN 的方法传播", "原作将图投影与图神经网络用于文本到 SQL 解析。",
                    "本轮确认了背景提及和基线比较。一个原始系统正向判定实际引用的是 GPT-3 Codex，参考文献后缀也与 ShadowGNN 不同。剔除这条归因后，当前样本没有确认到实质性正向采用。"),
    "W4412945617": ("F5-TTS 的实际采用", "原作提出以流匹配为基础的文本转语音模型。",
                    "F5R-TTS 采用它作为后续改造的骨干，属于直接建立在已有体系上的工作。UniAVGen 则在对比实验流程中用它生成音频，使用范围限于该流程。Koel-TTS 将其作为基线，报告自身的比较结果。"),
    "W2515753980": ("噪声鲁棒语音识别的设计借鉴", "原作用很深的卷积网络改善噪声条件下的语音识别。",
                    "后续单通道音频源分离论文在构建卷积去噪自编码器时，把两篇文献共同列作 3×3 卷积核设置的出处。这里能确认的是有明确尺寸证据的局部设计借鉴，无法把来源唯一归给一篇论文。"),
}
ADJUST = {
    "E-480011336c4eb4b50859": ("引用对象待查", "正文指向 Chen et al., 2021a 的 GPT-3 Codex。ShadowGNN 的参考条目是 2021b，原主张不能支持对 ShadowGNN 的复用。", False),
    "E-f5030b1f45e069111cd2": ("基线比较", "F5-TTS 被列作对比系统。表格用于报告基准指标，现有证据没有直接评价 F5-TTS 的贡献。", False),
    "E-d083b7da614c9aed5ea9": ("局部设计借鉴", "该论文采用 3×3 卷积核，原文同时引 [11, 16]，因此只能将代表作视为两个并列来源之一。", True),
    "E-e9af602d09e7f4f34199": ("资源复用", "正文明确将 WebSRC 列入文档问答任务使用的数据集，片段没有单独交代 WebSRC 的训练与评估划分。", True),
}
LABEL = {"method_adoption":"方法采用","resource_reuse":"资源复用","extension":"研究扩展","comparison":"基线比较"}
REF = "https://chatgpt.com/s/t_6b1bfeed69348191a64f68b3a5a7bdf3"


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def esc(value):
    return escape(str(value or ""), quote=True)


def link(url, label):
    return f'<a href="{esc(url)}">{esc(label)}</a>'


def evidence_card(title, category, judgment, ev, report):
    first = ev[0]
    return (f'<details><summary>{esc(title)} <span>{esc(category)}</span></summary>'
            f'<p>{esc(judgment)}</p><blockquote lang="en">{esc(first["quote"])}</blockquote>'
            f'<p class="muted">所读版本的 PDF 第 {first["page"]} 页 · {esc(first.get("marker"))}</p>'
            f'<p>{link(first["source_url"],"打开所读原文")} · ' +
            " · ".join(link(report + "#" + e["id"],e["id"]) for e in ev) + '</p></details>')


def main():
    people, rows, chapters, overview = [], [], [], []
    raw_positive = reviewed = background = 0
    for run in RUNS:
        catalog, table, coverage = [read(run / n) for n in ("catalog.json","evidence.json","coverage.json")]
        config = read(run / "effective-config.json")
        person = config["scholar"]["name"]
        path = "../runs/" + run.name
        report = path + "/report.html"
        identity = catalog["identity"]
        url = identity["homepage"]["url"]
        person_count = 0
        sections = []
        for group in catalog["groups"]:
            work = group["representative"]
            id_ = work["id"].rsplit("/",1)[-1]
            title, contribution, interpretation = ANALYSIS[id_]
            stats = next(r for r in coverage["by_work"] if r["work"] == work["id"])
            cards = []
            work_count = 0
            background += stats["background"]
            distribution = {label:0 for label in ("方法采用","资源复用","研究扩展","明确评价","局部设计借鉴")}
            for pair in table["pairs"]:
                entry = pair["approved"].get("body")
                if pair["target"]["id"] != work["id"] or not entry:
                    continue
                verdict, ev = entry["verdict"], entry["evidence"]
                candidate = verdict["evaluation"] == "positive" or (
                    verdict["use"] in {"method_adoption","resource_reuse","extension"} and verdict["evaluation"] != "negative")
                if not candidate:
                    continue
                category = LABEL.get(verdict["use"],"明确评价")
                category, judgment, accepted = ADJUST.get(ev[0]["id"], (category,verdict["text"],True))
                work_count += int(accepted)
                if accepted and category in distribution:
                    distribution[category] += 1
                raw_positive += 1
                cards.append(evidence_card(pair["citing"]["title"],category,judgment,ev,report))
                for e in ev:
                    rows.append([person,work["title"],pair["citing"]["title"],category,int(accepted),e["id"],e["quote"],
                                 e["page"],e["source_url"],judgment])
            if not cards:
                cards.append("<p>本轮尚无通过复核的正向案例。背景提及、比较和材料缺口见个人运行报告。</p>")
            person_count += work_count
            overview.append(f'<tr><th scope="row">{link("#"+id_,title)}</th><td>{esc(person)}</td>'
                            f'<td>{stats["admitted"]}</td><td>{stats["located"]}</td><td>{work_count}</td></tr>')
            sections.append(f'<article id="{id_}"><h3>{esc(title)}</h3><p class="muted">{esc(work["title"])} · '
                            f'{work["year"]} · {link("https://doi.org/"+work["doi"],"原代表作")}</p>'
                            f'<p><strong>研究贡献</strong> {esc(contribution)}</p><p><strong>入选理由</strong> {esc(work["selection_reason"])}。</p>'
                            f'<p>{esc(interpretation)}</p><p class="counts">纳入 {stats["admitted"]} · 全文 {stats["fulltext"]} · '
                            f'正文定位 {stats["located"]} · 背景提及 {stats["background"]} · 复核后正向 {work_count}</p>'
                            + bars("正向影响类型", [(k,n,"accent") for k,n in distribution.items()], max(1,work_count))
                            + "".join(cards) + "</article>")
        reviewed += person_count
        people.append((person,person_count,report))
        chapters.append(f'<section><h2 id="{esc(person)}">{esc(person)}</h2><p>上海交通大学 · '
                        f'{link(url,"官方主页")} · {link(identity["author_id"],"OpenAlex 作者记录")} · '
                        f'{link(report,"个人运行报告")} · {link(path+"/evidence.json","原始证据 JSON")}</p>'
                        + "".join(sections) + "</section>")
    supplement = "../runs/sjtu-dual-f5tts-review/R-21d988b8ac8048564f3b.html"
    decision = "../runs/sjtu-large-20261211-2/events.json"
    css = """
    :root{font:16px/1.72 'Microsoft YaHei','Noto Sans SC',sans-serif;color:#16303b;background:#f3f7f5}
    *{box-sizing:border-box}body{margin:0}header{padding:3rem 1.4rem;background:#123d42;color:white}
    header div,main{max-width:70rem;margin:auto}header p{color:#c6e4dc;margin:0}h1{font-size:clamp(2rem,5vw,3rem);line-height:1.22}
    main{padding:1.5rem 1rem 4rem}nav{display:flex;flex-wrap:wrap;gap:.5rem 1.4rem;margin-bottom:1.4rem}
    .metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(10rem,1fr));gap:.6rem}
    .metrics div,section,article{background:white;border:1px solid #d4e2de;border-radius:.65rem;padding:1rem 1.2rem}
    .metrics strong{font-size:1.8rem;color:#136b5f;display:block}section{margin-top:1.2rem}article{margin-top:1rem}
    h2,h3{line-height:1.35}h2{margin-top:.2rem}h3{margin:.3rem 0}.muted{color:#49636c}
    a{color:#11665e;text-underline-offset:.2em;overflow-wrap:anywhere}
    .counts,blockquote{background:#eef6f3;padding:.65rem .9rem}blockquote{margin:.55rem 0;border-left:3px solid #5a9386}
    details{border-top:1px solid #dce7e3;padding:.6rem 0}summary{cursor:pointer;font-weight:600}
    summary span{display:inline-block;color:#226f62;font-size:.87em;margin-left:.45rem}
    table{width:100%;border-collapse:collapse}th,td{text-align:left;border-bottom:1px solid #e0e9e5;padding:.5rem;vertical-align:top}
    @media print{details{break-inside:avoid}}
    """ + CHART_CSS
    toc = " ".join(link("#"+n,n) for n,_,_ in people)
    roster = "、".join(f"{n} {k} 条" for n,k,_ in people)
    outcomes = bars("引用核查结果", [("实质性正向",reviewed,"accent"),("背景提及",background,""),
                    ("其他已验收结论",71-reviewed-background,""),("用途未确认",120-71,"warning")],120)
    coverage_funnel = funnel([("纳入后续配对",120),("取得全文",107),("定位正文引文",94),("复核后正向",reviewed)])
    html = f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>三位学者的学术影响力调研</title><style>{css}</style>
    <header><div><p>上海交通大学 · 代表作后续引文调查</p><h1>三位学者的学术影响力调研</h1>
    <p>从代表作的研究贡献出发，核对后续论文如何使用它。</p></div></header><main>
    <nav>{toc} {link("#identity","重要引用者")} {link("#decision","智能体决策")} {link("#scope","范围与局限")}</nav>
    <div class="metrics"><div><strong>6</strong>篇代表作</div><div><strong>120</strong>个核查配对</div>
    <div><strong>94</strong>个定位正文引文</div><div><strong>{reviewed}</strong>个复核后正向配对</div></div>
    <section><h2>核心发现</h2><p>王瑞的翻译提示模板在后续文档翻译中被复用。陈露的 WebSRC 在网页与文档理解任务中既用作评测数据，也用于构建新数据。
    俞凯的 F5-TTS 进入后续模型的骨干和实验流程，语音识别代表作另有一处可定位的局部设计借鉴。复核后分别确认 {roster}。</p>
    {outcomes}
    <table><thead><tr><th scope="col">代表作</th><th scope="col">学者</th><th scope="col">纳入</th><th scope="col">正文定位</th>
    <th scope="col">正向</th></tr></thead><tbody>{''.join(overview)}</tbody></table></section>
    {''.join(chapters)}
    <section id="identity"><h2>重要引用者</h2><p>120 个主样本中，身份分支没有核实可发布的重要引用者记录。补充复验使用独立样本。
    在 ZipVoice 中，Daniel Povey 位列第九作者，IEEE Fellow 身份经 ISCA 官方程序册核实。正文证据表明 ZipVoice 团队在消融实验中测试了 F5-TTS 的文本细化方案。</p>
    <div class="chart"><h3>补充样本的引用关系</h3><div class="relationship"><strong>俞凯 · F5-TTS</strong>
    <div>{link(supplement+"#E-9ec2da4880b7d0ff5703","ZipVoice · 消融实验采用")}</div>
    <div>{link(supplement+"#I-b2a20a351bdc9e258381","Daniel Povey · 共同署名 · IEEE Fellow")}</div></div></div>
    <p>{link(supplement+"#E-9ec2da4880b7d0ff5703","ZipVoice 正文证据")} · {link(supplement+"#I-b2a20a351bdc9e258381","署名及官方身份来源")}</p></section>
    <section id="decision"><h2>智能体怎样判断一处组引</h2>
    <ol><li>mPLUG-DocOwl 1.5 将 WebSRC 与其他资料一起列在网页截图场景的引文中。初始材料无法判断是否实际使用了数据。</li>
    <li>智能体在事件 46 选择扩读，事件 47 保存了扩展后的原文片段。</li>
    <li>扩读后，事件 50 提交背景提及的判断。事件 51 复查引用位置，事件 57 通过语义验收。</li></ol>
    <p>{link(decision,"原始事件记录")} · {link("../runs/sjtu-large-20261211-2/report.html#E-84947160fbe355baa679","扩读后的原文证据")}</p></section>
    <section id="scope"><h2>调查范围与过滤</h2><p>文献发表筛选窗口为 2015–2026 年。以 OpenAlex 获取直接引文，按代表作分别去重。
    代表作按研究词和数据库被引量筛选。候选优先可获取公开版本，并按主题词和文献类型排序。每篇代表作纳入 20 个后续配对。</p>
    {coverage_funnel}<p>正文定位覆盖率 78.3%（94 / 120）。</p>
    <p>120 个配对中，107 个取得全文，94 个定位正文引文，72 个在原系统通过语义验收。报告逐条复核原系统标为正向的 {raw_positive} 个配对。
    其中 1 个存在引文对象错配，另 1 个仅支持基线比较。复核后保留 {reviewed} 个正向配对。个人原始报告可回查系统当时的判定。</p>
    <p>调查受开放全文、PDF 提取、引文消歧和身份核查预算影响。各代表作的正向数只描述本次样本，不能用作三位学者整体影响力排名。</p>
    <p>{link("sjtu-复核证据表.csv","下载复核证据表 CSV")} · {link("sjtu-final-20261211.html","原始批次总览")} · {link(REF,"报告结构参考")}</p></section>
    </main></html>'''
    (OUT / "sjtu-学术影响力调研报告.html").write_text(html,encoding="utf8")
    with (OUT/"sjtu-复核证据表.csv").open("w",newline="",encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow(["学者","代表作","后续论文","复核分类","计入正向","证据 ID","原文短引","PDF 页","原文链接","判断依据"])
        writer.writerows(rows)


if __name__ == "__main__":
    main()
