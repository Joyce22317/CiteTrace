"""Create the six-page PDF course report with local, embedded Chinese fonts."""
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from course_summary import ROOT, summarize

INK = colors.HexColor("#152D41")
TEAL = colors.HexColor("#106A62")
GRAY = colors.HexColor("#546A75")
PALE = colors.HexColor("#EAF3F3")
FONT_DIR = Path(r"C:\Windows\Fonts")
pdfmetrics.registerFont(TTFont("CJK", str(FONT_DIR / "msyh.ttc"), subfontIndex=0))
pdfmetrics.registerFont(TTFont("CJK-Bold", str(FONT_DIR / "msyhbd.ttc"), subfontIndex=0))

styles = {
    "title": ParagraphStyle("title", fontName="CJK-Bold", fontSize=29, leading=42, textColor=INK, wordWrap="CJK"),
    "subtitle": ParagraphStyle("subtitle", fontName="CJK", fontSize=13, leading=22, textColor=GRAY, wordWrap="CJK"),
    "heading": ParagraphStyle("heading", fontName="CJK-Bold", fontSize=20, leading=31, textColor=INK, wordWrap="CJK"),
    "label": ParagraphStyle("label", fontName="CJK-Bold", fontSize=11, leading=19, textColor=TEAL, wordWrap="CJK"),
    "body": ParagraphStyle("body", fontName="CJK", fontSize=11, leading=20, textColor=INK, alignment=TA_LEFT,
                           wordWrap="CJK", spaceAfter=11),
    "cell": ParagraphStyle("cell", fontName="CJK", fontSize=9.1, leading=14, textColor=INK, wordWrap="CJK"),
    "quote": ParagraphStyle("quote", fontName="CJK", fontSize=11, leading=19, textColor=TEAL,
                            leftIndent=11, rightIndent=11, spaceAfter=11),
}
story = []


def p(value, style="body"):
    story.append(Paragraph(escape(value), styles[style]))


def jump(title, note):
    story.append(PageBreak())
    p(note, "label")
    p(title, "heading")
    story.append(Spacer(1, 7*mm))


def section(title, value):
    p(title, "label")
    p(value)


def table(headers, rows, widths):
    values = [[Paragraph(escape(str(cell)), styles["cell"]) for cell in row] for row in [headers, *rows]]
    t = Table(values, colWidths=[w*mm for w in widths], hAlign="LEFT", repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,0), PALE), ("VALIGN",(0,0),(-1,-1),"TOP"),
        ("LEFTPADDING",(0,0),(-1,-1),7), ("RIGHTPADDING",(0,0),(-1,-1),7),
        ("TOPPADDING",(0,0),(-1,-1),7), ("BOTTOMPADDING",(0,0),(-1,-1),7),
        ("LINEBELOW",(0,0),(-1,-1),0.4,colors.HexColor("#C7D8DD")),
    ]))
    story.append(t)
    story.append(Spacer(1, 5*mm))


def decorate(canvas, doc):
    canvas.saveState()
    canvas.setFillColor(TEAL)
    canvas.rect(0, doc.pagesize[1]-6*mm, doc.pagesize[0], 6*mm, stroke=0, fill=1)
    canvas.setStrokeColor(colors.HexColor("#C7D8DD"))
    canvas.line(23*mm, 17*mm, 187*mm, 17*mm)
    canvas.setFont("CJK", 9)
    canvas.setFillColor(GRAY)
    canvas.drawString(23*mm, 11.5*mm, "学者引用调研智能体  /  课程设计报告")
    canvas.drawRightString(187*mm, 11.5*mm, str(doc.page))
    canvas.restoreState()


def make():
    rows = summarize()
    by_id = {r["folder"]:r for r in rows}
    extra = by_id["kai-yu-extension"]
    zip_body = next(c for c in extra["cases"] if c["citing"].startswith("ZipVoice") and c["role"] == "body")
    zip_id = next((c for c in extra["cases"] if c["citing"].startswith("ZipVoice") and c["role"] == "identity"), None)

    story.append(Spacer(1, 12*mm))
    p("自然语言处理课程设计", "label")
    p("学者引用调研智能体", "title")
    p("从代表作的后续直接引文中查证方法采用、资源复用与引用者身份", "subtitle")
    p("2026 年 12 月 11 日", "subtitle")
    story.append(Spacer(1, 12*mm))
    section("任务与范围", "从上海交通大学授课老师的公开身份出发，收集发表记录，自动筛选代表作并进入后续论文原文。"
            "调查对象为王瑞、陈露与俞凯。另用普林斯顿大学 Danqi Chen 的独立配置测试同一流程。")
    section("产出与验收", "每个运行目录包含中文 HTML 报告、JSON 证据表、覆盖统计、SQLite 状态库、模型动作与裁决索引。"
            "主张依赖能回查的原文短引、文件页序和实际版本。身份主张还需关联官方材料及论文署名。")
    section("代表性发现", "WebAgent 团队通过 WebSRC 评估其静态 HTML 理解能力。F5R-TTS 以 F5-TTS 为骨干进行改造。"
            "ZipVoice 在消融实验中测试了 F5-TTS 的文本条件细化方法，并记录了适用条件与结果差异。")
    section("成员", "组员姓名、学号和实际分工待组员确认。第 6 页列出待填写项。")

    jump("系统结构与调查边界", "系统设计")
    table(["环节", "输入与处理", "可核查输出"], [
        ["Catalog", "姓名、学校主页和作者 ID 或身份锚点。限定时间与研究范围后，按引用数筛代表作。用 cites 查入边并回查后续作品的 referenced_works。", "候选登记、版本归并、排除原因"],
        ["Controller", "一个调度入口，将代表作与每篇后续作品配对。并发运行两个共用循环，管理参数、预算、超时、重复与恢复。", "任务、工具日志和快照索引"],
        ["正文 Agent", "先读取公开版本并寻找参考条目与正文标记，按材料需要扩读、换版本、提交或停止。", "页码、偏移、标记、短引和版本"],
        ["身份 Agent", "从完整署名结合机构、作者 ID 和官方搜索发现待核查作者。", "署名位次、机构线索、头衔和官方片段"],
        ["共用验收", "程序重放来源与原文，再由独立验收提示核对引用用途、头衔归属和可发布表述。", "裁决、反馈和 HTML 与 JSON 结果"],
    ], [29, 86, 49])
    section("状态与预算", "每次作用于网络或模型的调用都记录签名与状态，HTTP、工具和模型有独立上限。"
            "未知远程结果的中断调用保留原预算消耗。成功的快照按内容哈希复用，失效证据重新核查。")
    section("与课程要求的对应", "架构选择来自项目实施交接，端到端、原文回查、证据触发动作和原始结果保留对应课程四项最低标准。")

    jump("三位老师的真实运行覆盖", "运行结果")
    table(["学者", "代表作", "检索", "纳入", "全文", "定位", "正向", "知名署名"], [
        [r["name"], r["representatives"], *[r["counts"][k] for k in
        ("retrieved","admitted","fulltext","located","positive","identity_confirmed")]] for r in rows
    ], [46, 17, 17, 17, 17, 17, 15, 18])
    section("范围与分母", "表中数据为修订后的各次运行。检索共计各代表作登记的直接被引记录，纳入后按代表作与引用论文配对计数。"
            "同一论文在同一代表作下只计一次。俞凯补充样本使用更聚焦的流匹配与改进相关词，单独列出。")
    section("筛选规则", "使用 OpenAlex 核对直接引文，优先可读版本和相关研究词，再在排名内按被引量选取。"
            "三位教师常规抽样每篇代表作核查 4 篇。俞凯补充样本核查 5 篇。")
    section("一般化验证", "Danqi Chen 使用独立配置与相同的调用入口。发表记录、被引检索、正文定位和复核均产生了真实记录。"
            "小样本保留未确认事项。")
    section("运行条件", "实际模型为 MiniMax-M3.1-Flash。DeepSeek 凭据返回 401。课程样本未使用 OpenAI 或本地模型进行在线验收。")

    jump("F5-TTS 的采用与引用者身份", "代表作案例")
    section("代表作与引文方向", "俞凯的官方主页与作者署名锚点用于消歧。F5-TTS 按研究范围与被引排序入选。"
            "OpenAlex 返回后续直接引文，并在后续作品的参考文献 ID 上再次检查。")
    section("F5R-TTS 的直接采用", "F5R-TTS 第 2 个 PDF 页面以 [7] 对应 F5-TTS。"
            "原文明确说 F5-TTS 被采用为改造的骨干，正文另外交代后续设计。")
    p("“F5-TTS [7] is adopted as the backbone for our modifications.”", "quote")
    p("证据 E-0b9f808544a7e474c842。实际版本 arXiv:2504.02407。按来源链接和页序可重开。")
    section("ZipVoice 的消融实验", "ZipVoice 第 6 个 PDF 页面明确测试 F5-TTS 的 ConvNeXt 文本条件细化。"
            "模型裁决保留了词错误率改善以及相对自身平均上采样方案的限制。")
    p("证据 " + zip_body["ids"][0] + "。实际版本 arXiv:2506.13053。")
    if zip_id:
        section("同篇论文的知名署名", "Daniel Povey 位于 ZipVoice 第 9 署名位。系统首先主动提出核查该作者，"
                "因初次人数上限而停止。另存的公开补证提供 Interspeech 2023 官方程序册第 36 页，"
                "由程序和验收模型再确认 IEEE Fellow 头衔及小米署名关联。引用用途归于 ZipVoice 团队。")
        p("身份记录 " + zip_id["ids"][0] + "。")
    else:
        section("署名调查", "ZipVoice 的初次身份 Agent 达到人数上限。后续另行保留公开来源补查轨迹。")

    jump("组引触发扩读与裁决收窄", "真实动作回放")
    table(["观察", "动作或结果"], [
        ["中间证据", "FELLE 正文第 2 个 PDF 页面出现 [8, 17, 42]。F5-TTS 与其他工作并列，需要核实语义指向。"],
        ["Agent 决策", "事件 44 选择 read_span 扩读同页附近。理由是核对该论文如何归类和提及 F5-TTS。"],
        ["工具结果", "扩读保留新证据版本，同时另一处单引 [8] 讨论先验分布难以精确定义。"],
        ["两级验收", "事件 48 通过程序核查，随后独立 Verifier 收窄为背景性讨论，保留两处实际证据。"],
    ], [37, 127])
    section("在哪里看依据", "运行 kai-yu-extension，任务 T-a8f808184c34a40e152d。"
            "原文版本 arXiv:2502.11128，证据 E-e2327dbfc3c9386229a3 和 E-7da3044897a6e17e0b7d。")
    section("原文支持什么", "正文可支撑这篇后续论文将 F5-TTS 纳入相关工作分类，并在方法讨论处引用它。作者归因和引用作用以所读片段为限。")
    section("材料缺失时的处理", "保留图谱中的直接引文关系，把引用用途标成待确认。全文不可得或正文未定位时不进入正向发现。")
    section("另一类证据", "陈露样本的 WebAgent 正文第 6 个 PDF 页面明确把 WebSRC 用作测试基准，并回指附录 E。"
            "证据 E-349bfa83b68545c5b460。")

    jump("验收、局限与组内说明", "交付与复现")
    section("四项最低标准", "三位教师已完成端到端调查。正式发布的影响力主张有短引和定位，报告与证据表逐项执行离线检查。"
            "真实日志记录证据触发的扩读、身份查证和停止。原始输出与修订并存。")
    section("误判与修订", "首次模型把部分组引中对整个研究方向的概括、单纯的排名或 CNN 架构的一般优点计为明确正面评价。"
            "定向复核只重验受影响条目，并保留原始裁决。语义核查抽查了方法采用、资源复用、混合评价和身份归因。")
    section("资料局限", "公开访问与 OA 元数据的跨版本关联存在缺口。多栏 PDF、数字区间及同姓同年会让定位或归因失败。"
            "身份样本有限。此次调查无正确率和消融结论。")
    table(["待确认组员", "任务分项及实际贡献"], [
        ["成员一（姓名／学号待填）", "待填"],
        ["成员二（姓名／学号待填）", "待填"],
        ["成员三（姓名／学号待填）", "待填"],
    ], [73,91])
    section("AI 使用说明", "Codex 参与代码实现、真实联调、证据抽核和报告制作。系统用 MiniMax 在线选择调查动作、复核主张。"
            "程序校验以保留的原始材料为依据。追加来源与定向复核在 revisions.json 标记。")
    section("复现材料", "README 说明模型配置、运行参数和恢复。各原始目录含 SQLite、HTML、证据 JSON、事件日志与 Prompt。")
    out = ROOT / "output/课程设计报告.pdf"
    doc = SimpleDocTemplate(str(out), pagesize=(210*mm,297*mm), leftMargin=23*mm,rightMargin=23*mm,
                           topMargin=22*mm,bottomMargin=27*mm, title="学者引用调研智能体", author="课程项目组")
    doc.build(story,onFirstPage=decorate,onLaterPages=decorate)


if __name__ == "__main__":
    make()
