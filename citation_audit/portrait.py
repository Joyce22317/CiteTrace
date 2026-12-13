"""Scholar imagery and publication topic counts. No inference from photos."""
import base64
import hashlib
import xml.etree.ElementTree as ET
import json
from urllib.parse import unquote, quote
from collections import Counter
from pathlib import Path
from functools import lru_cache
from html import escape
from math import sqrt
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .net import Unavailable


PRESETS = {"rui-wang": "sjtu_rui_wang.json", "lu-chen": "sjtu_lu_chen.json", "kai-yu": "sjtu_kai_yu.json"}


@lru_cache(maxsize=1)
def course_profiles():
    profiles = {}
    for filename in PRESETS.values():
        path = Path(__file__).resolve().parents[1] / "configs" / filename
        person = json.loads(path.read_text(encoding="utf-8-sig"))["scholar"]
        profiles[person["openalex_id"]] = person
    return profiles


def course_photo(author_id, read):
    person = course_profiles().get((author_id or "").split("/")[-1])
    if person:
        page = person["homepage"]
        image = source_photo(read(page), page, [person["name"], *person["aliases"]])
        if image:
            return embedded(read(image)), page, "学院主页"
    return None


def source_photo(raw, url, names):
    soup = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
    def compact(s):
        return re.sub(r"[\W_]+", "", s.casefold())
    names = {compact(n) for n in names if n}
    title = compact(" ".join(t.get_text(" ") for t in soup.select("title,h1")))
    if not any(n and title.startswith(n) for n in names):
        return None
    matches = set()
    for image in soup.select("img[src]"):
        alt = compact(image.get("alt", ""))
        if not (any(n and n in alt for n in names) or
                image.get("itemprop") == "image" or
                {"imgk", "img_d"}.issubset(image.parent.get("class", [])) or
                image.find_parent(class_=re.compile(r"^(profile-photo|headshot|portrait)$"))):
            continue
        src = urljoin(url, image["src"])
        if urlsplit(src).netloc == urlsplit(url).netloc and src.startswith("https://"):
            matches.add(src)
    return next(iter(matches)) if len(matches) == 1 else None


def embedded(raw):
    if raw.startswith(b"\xff\xd8\xff"):
        kind = "jpeg"
    elif raw.startswith(b"\x89PNG\r\n\x1a\n"):
        kind = "png"
    else:
        raise ValueError("仅支持 JPEG 和 PNG")
    return "data:image/" + kind + ";base64," + base64.b64encode(raw).decode("ascii")


def commons_photo(orcid, read):
    identifier = (orcid or "").rstrip("/").split("/")[-1]
    if not re.fullmatch(r"\d{4}-\d{4}-\d{4}-\d{3}[0-9X]", identifier):
        return None
    query = ('SELECT ?person ?image WHERE {?person wdt:P496 "' + identifier +
             '"; wdt:P31 wd:Q5. OPTIONAL { ?person wdt:P18 ?image. }} LIMIT 8')
    raw = read("https://query.wikidata.org/sparql", {"query":query, "format":"json"})
    rows = json.loads(raw)["results"]["bindings"]
    if len({r["person"]["value"] for r in rows}) != 1 or len(rows) == 8:
        return None
    for row in rows:
        path = unquote(row.get("image", {}).get("value","").split("FilePath/")[-1]).replace(" ", "_")
        if "/" in path or not path.lower().endswith((".jpg", ".jpeg", ".png")):
            continue
        digest = hashlib.md5(path.encode(), usedforsecurity=False).hexdigest()
        filename = quote(path, safe="(),-_.")
        url = f"https://upload.wikimedia.org/wikipedia/commons/thumb/{digest[0]}/{digest[:2]}/{filename}/250px-{filename}"
        return embedded(read(url)), "https://commons.wikimedia.org/wiki/File:" + filename, "Wikimedia Commons"
    return None


def loop_photo(orcid, read):
    identifier = (orcid or "").rstrip("/").split("/")[-1]
    if not re.fullmatch(r"\d{4}-\d{4}-\d{4}-\d{3}[0-9X]", identifier):
        return None
    raw = read(f"https://pub.orcid.org/v3.0/{identifier}/person")
    try:
        doc = ET.fromstring(raw)
    except ET.ParseError:
        return None
    ids = {node.findtext("{*}external-id-value") for node in doc.findall(".//{*}external-identifier")
           if node.findtext("{*}external-id-type") == "Loop profile" and
           node.findtext("{*}external-id-relationship") == "self"}
    if len(ids) == 1:
        profile = ids.pop()
        if profile and re.fullmatch("[0-9]{1,14}", profile):
            image = read(f"https://loop.frontiersin.org/images/profile/{profile}/203")
            return embedded(image), f"https://loop.frontiersin.org/people/{profile}/overview", "Frontiers Loop"
    return None


def linked_photo(orcid, read):
    for provider in (commons_photo, loop_photo):
        try:
            if result := provider(orcid, read):
                return result
        except (Unavailable, ValueError, OSError, KeyError, TypeError, AttributeError, RuntimeError):
            continue
    return None


def sample_portrait(key):
    # Use only a previously sourced photo for the same OpenAlex author ID.
    sources = {
        "A5023802054": ("rui_wang", "Dan Roth"),
        "A5002971435": ("lu_chen", "Aleksandra Faust"),
        "A5036357902": ("lu_chen", "Philip S. Yu"),
        "A5165945433": ("kai_yu", "Jie Tang"),
    }
    item = sources.get((key or "").split("/")[-1])
    if not item:
        return None
    folder, name = item
    path = Path(__file__).resolve().parents[1] / "docs/samples" / folder / "report.html"
    if path.is_file():
        soup = BeautifulSoup(path.read_text(encoding="utf8"), "html.parser")
        img = soup.select_one(f'.researcher .face img[alt="{name}"]')
        if img:
            return img["src"], img.parent["href"], "照片来源 · " + name
    return None


def portraits(state, net, identity, pairs):
    result = {}
    person = identity["person"]
    def read(url, params=None):
        return net.get(url, "portrait", extension="portrait", params=params, limit=2_000_000)[0]
    def fetch(key, names, page, orcid):
        try:
            if not page and (photo := course_photo(identity.get("author_id") if key == "target" else key, read)):
                result[key] = photo
                return
            if page and page.get("snapshot", "").endswith((".html", ".body")):
                url = source_photo(state.read(page["snapshot"]), page["url"], names)
                if url:
                    result[key] = (embedded(read(url)), page["url"], "主页照片")
                    return
        except (Unavailable, ValueError, OSError, KeyError, TypeError, RuntimeError) as exc:
            state.event("portrait", "portrait_skipped", reason=type(exc).__name__)
        try:
            if photo := linked_photo(orcid, read):
                result[key] = photo
        except (Unavailable, ValueError, OSError, KeyError, TypeError, RuntimeError, AttributeError) as exc:
            state.event("portrait", "portrait_skipped", reason=type(exc).__name__)
    record = identity.get("record") or {}
    fetch("target", [person["name"], *person.get("aliases", []),record.get("display_name")], identity.get("homepage"),
          record.get("orcid") or (record.get("externalIds") or {}).get("ORCID"))
    seen = set()
    for pair in pairs:
        record = pair["approved"].get("identity")
        if not record:
            continue
        e = record["evidence"][0]
        author = e["author"]
        key = author.get("id") or author["name"]
        if key in seen or len(seen) >= 6:
            continue
        seen.add(key)
        if photo := sample_portrait(key):
            result[key] = photo
            continue
        fetch(key, [author["name"]], {"url": e["source_url"], "snapshot": e["snapshot"]}, author.get("orcid"))
    return result


def avatar(name, photo=None):
    if photo:
        data, source, credit = photo
        return (f'<a class="face" href="{escape(source)}" title="{escape(credit)} · 查看来源">'
                f'<img alt="{escape(name)}" src="{escape(data)}"></a>')
    words = name.replace(",", " ").split()
    initials = "".join(w[0] for w in words[:2]) if len(words)>1 else name[:2]
    return f'<span class="face" aria-hidden="true">{escape(initials.upper())}</span>'


def cover(name, affiliation, identifier, subtitle, photo, tags, links):
    lines = "".join(f'<ellipse cx="250" cy="135" rx="{102+i*14}" ry="{45+i*9}" transform="rotate({-42+i*8} 250 135)"/>' for i in range(11))
    chips = "".join(f'<span>{escape(x)}</span>' for x in tags[:5])
    return f"""<header class="cover">
    <svg aria-hidden="true" viewBox="0 0 500 270" fill="none" stroke="#91e4ce" stroke-width="1">{lines}
    <g fill="#c0f1d5"><circle cx="145" cy="173" r="6"/><circle cx="342" cy="47" r="4"/>
    <circle cx="303" cy="203" r="9"/></g></svg>
    <div class="brand"><b>CiteTrace</b>　 /　 学术影响力调研</div>
    <div class="byline">{avatar(name,photo)}<div><h1>{escape(name)}<small>{escape(subtitle)}</small></h1>
    <div class="aff">{escape(affiliation)}　·　{escape(identifier)}</div>
    <div class="chips">{chips}</div></div></div><div class="credits">{links}</div></header>"""


TRANSLATIONS = {
    "Multimodal Machine Learning Applications":"多模态机器学习应用",
    "Advanced Neural Network Applications":"高级神经网络应用",
    "Reinforcement Learning in Robotics":"机器人强化学习",
    "Robot Manipulation and Learning":"机器人操作与学习",
    "Domain Adaptation and Few-Shot Learning":"领域适配与小样本学习",
    "Advanced Image and Video Retrieval Techniques":"图像与视频检索",
    "Natural Language Processing Techniques":"自然语言处理技术",
    "Speech Recognition and Synthesis":"语音识别与合成",
    "Information Retrieval and Search Behavior":"信息检索与搜索行为",
    "Translation Studies and Practices":"翻译研究与实践",
    "Topic Modeling":"主题建模",
    "Sentiment Analysis and Opinion Mining":"情感分析与观点挖掘",
    "Computer Science":"计算机科学",
    "Speech and Audio Processing":"语音与音频处理",
    "Speech and dialogue systems":"语音与对话系统",
    "Music and Audio Processing":"音乐与音频处理",
    "Web Data Mining and Analysis":"网页数据挖掘与分析",
    "AI in Service Interactions":"服务交互中的人工智能",
    "Advanced Database Systems and Queries":"高级数据库系统与查询",
    "Handwritten Text Recognition Techniques":"手写文本识别技术",
}
COLORS = ["#12695f","#305baa","#96511b","#51449a","#086d8a","#92516c"]


def frequencies(rows):
    counts = Counter()
    total = 0
    for row in rows:
        if row["status"] not in {"纳入", "超出核查上限"}:
            continue
        total += 1
        counts.update(dict.fromkeys((t for t in row["work"].get("topics") or [] if t), 1))
    return total, counts.most_common(6)


def chen_bibliography(papers):
    items = []
    for paper in papers:
        items.append(f'<li><b>{paper["year"]} · {escape(paper["venue"])}</b>　'
                     f'<a href="{escape(paper["pdf"])}">{escape(paper["title"])}</a>'
                     f'<small>{escape(paper["authors"])} · {escape(paper["topic"])}</small></li>')
    return ('<details id="chen-papers"><summary>展开 95 篇论文清单 · 点击题名查阅原文</summary>'
            '<p>按交大 X-LANCE 作者档案 ~1515 匹配，逐篇核对 PDF 首页署名。'
            '2014–2026 年，会议 77 篇、期刊 18 篇。含合著，未限定第一或通讯作者。'
            '实验室目录可能未收齐所有成果。发表年份按目录分组。</p>'
            '<a href="https://www.cs.sjtu.edu.cn/jiaoshiml/chenlu.html">学院教师页</a> · '
            '<a href="https://coai-sjtu.github.io/">个人主页</a> · '
            '<a href="https://x-lance.sjtu.edu.cn/papers">实验室论文库</a>'
            '<ol>' + ''.join(items) + '</ol></details>')


def topic_panels(results, fixed=False):
    """Keep the author's publication corpus separate from the citing papers."""
    rows = results["publication_rows"]
    note = "按目标作者署名统计，含未选为代表作的论文。"
    author = (results.get("identity", {}).get("author_id") or "").split("/")[-1]
    profile = None
    if fixed and author in course_profiles():
        path = Path(__file__).resolve().parents[1] / "configs" / "campus_topics.json"
        profile = json.loads(path.read_text(encoding="utf8")).get(author)
    papers = []
    if fixed and author == "A5100605093":
        papers = json.loads(path.with_name("lu_chen_publications.json").read_text(encoding="utf8"))
        rows = [{"status": "纳入", "work": {"topics": [p["topic"]]}} for p in papers]
        note = "交大 X-LANCE 论文库 · 2014–2026 年。会议 77 篇，期刊 18 篇。下方列出逐篇署名和原文。"
    elif profile:
        rows = [{"status": "纳入", "work": {"topics": tags}} for tags in profile["works"].values()]
        note = (f'固定发表样本共检索 {profile["scanned"]} 条记录，按机构、合作者与研究方向筛查并去重。'
                '仅反映本次样本，数据库可能存在同名或拆分记录。')
    else:
        rows = [dict(r, status="纳入") for r in rows if r["status"] in {
            "纳入", "超出核查上限", "超出配置的研究范围", "排除配置指定的代表作标题类型"}]
    citing = [p["citing"] for p in results["pairs"]]
    return (topics(rows, note=note, papers=papers) +
            topics([{"status":"纳入", "work":w} for w in citing], impact=True,
                   note="按引用代表作的论文统计，包含未定位正文的记录。同一论文只计一次，引用不代表认可。"))


def topics(rows, *, impact=False, note="", papers=None):
    from .catalog import duplicate_keys
    unique, seen = [], set()
    for row in rows:
        if row["status"] not in {"纳入", "超出核查上限"}:
            continue
        work = row["work"]
        keys = duplicate_keys(work) if work.get("id") else set()
        if not keys.intersection(seen):
            unique.append(row)
        seen.update(keys)
    rows = unique
    total, entries = frequencies(rows)
    anchor, kicker, title = (("impact-topics", "CITATION REACH", "学术影响力分布") if impact else
                             ("topics", "RESEARCH PROFILE", "学者研究方向分布"))
    heading = (f'<section class="topics" id="{anchor}"><div class="kicker">{kicker}</div>'
               f'<h2>{title}</h2><p><b>{total} 篇{"施引论文" if impact else "发表论文"}</b>　{escape(note)}</p>')
    if not entries:
        return heading + '<p>数据库未提供可统计的主题标签。</p></section>'
    dots, labels = [], []
    # Fixed non-overlapping slots even when all six counts tie.
    for i, (name, n) in enumerate(entries):
        x,y = [(149,86),(75,215),(224,215),(299,86),(373,215),(448,86)][i]
        if len(entries) <= 3:
            x,y = 262 + 156*(i-(len(entries)-1)/2),150
        radius = 72*sqrt(n/entries[0][1])
        color = COLORS[i]
        short = TRANSLATIONS.get(name, name)
        tag = {"多模态机器学习应用":"多模态学习","高级神经网络应用":"神经网络","机器人强化学习":"强化学习",
               "机器人操作与学习":"机器人操作","领域适配与小样本学习":"领域适配","图像与视频检索":"检索","自然语言处理技术":"自然语言处理","语音识别与合成":"语音技术"}.get(short,short)
        show = len(tag) <= 6 and radius > 10 + len(tag)*8
        caption = (f'<text x="{x}" y="{y+23}" font-size="17" fill="white">{escape(tag)}</text>' if show else "")
        number_y = y + radius + 27 if radius <= 24 else y-2 if show else y+9
        dots.append(f'<g><title>{escape(name)} · {n} 篇</title><circle cx="{x}" cy="{y}" r="{radius:.2f}" fill="{color}"/>'
                    f'<text x="{x}" y="{number_y}" font-size="30" font-weight="700" fill="{"white" if radius>24 else "#12304b"}">{n}</text>{caption}</g>')
        labels.append(f'<li style="--tone:{color}" title="{escape(name)}"><i></i><span>{escape(short)}</span><b>{n} 篇</b></li>')
    covered = sum(bool(r["work"].get("topics")) for r in rows if r["status"] in {"纳入", "超出核查上限"})
    caption = (f"{covered} 篇有数据库主题标签，{total-covered} 篇未标注。每篇可计入多个主题，仅展示前六项。"
               "气泡面积按本图篇数缩放。")
    appendix = ""
    if papers:
        caption = "按题名为每篇选取一个主要方向，六类合计 95 篇。此归类由报告整理，非学院官方分类。"
        appendix = chen_bibliography(papers)
    return heading + f"""
    <div class="topicgrid"><svg role="img" aria-label="主题篇数气泡图" text-anchor="middle" viewBox="0 0 525 300">{"".join(dots)}</svg>
    <ul>{"".join(labels)}</ul></div><small>{caption}</small>{appendix}</section>"""


def researcher(name, honor, relations, anchor, photo):
    return (f'<div class="researcher">{avatar(name, photo)}<div><a href="#{escape(anchor)}"><b>{escape(name)} ↗</b></a>'
            f'<div>{escape(honor)}</div><small>{escape(relations)}</small></div></div>')
