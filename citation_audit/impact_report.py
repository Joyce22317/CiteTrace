"""Render the full impact-report layout from the current run's evidence table."""
from collections import Counter, defaultdict
from pathlib import Path
import json
import re
from base64 import b64encode
from hashlib import sha256

from .portrait import TRANSLATIONS, avatar, researcher
from .quotation import presentation
from .report import CSS, USES_CN, h, link, pair_detail, positive_finding, source_link
from .report_selection import overview as selection_overview, ranking as selection_ranking, scored_works, work_details as representative_impact_details
from .report_scholars import author_profile, excluded_author, identifier, scholar_index
from .state import atomic_write

SECTIONS = [('scope', '调查范围与选文依据'), ('overview', '学术影响力总览'),
            ('distribution', '研究方向与学术影响力分布'), ('uses', '全量引用用途分析'),
            ('authors', '引用论文中的知名学者'), ('edition', '学术评价与原文证据'),
            ('works', '逐篇代表作的影响力'), ('network', '引用关系图谱'),
            ('all14', '原文证据回查'), ('coverage', '覆盖统计、筛选与局限'), ('decisions', '过程记录')]
USES = USES_CN | {'missing': '未通过验收', 'comparison': '实验比较', 'unclear': '用途待定'}
ORDER = (*USES_CN, 'missing')
SOLID = {'method_adoption', 'resource_reuse', 'extension'}
DIRECT = {'direct', 'joint', 'comparison'}
KINDS = {'direct': '直接肯定', 'joint': '共同肯定', 'comparison': '正向实验比较',
         'reported': '原作结果转述', 'table': '综述表格归纳', 'unclear': '评价语义待复核',
         'unreviewed': '评价线索', 'limitation': '局限性评价'}
COLORS = dict(zip(ORDER, ('#a1c394', '#70cbb8', '#bcaffb', '#8baebd', '#687871', '#c5a675', '#c58e84')))
LAYOUT_CSS = Path(__file__).with_name('impact.css').read_text(encoding='utf-8-sig')
LAYOUT_JS = Path(__file__).with_name('impact.js').read_text(encoding='utf-8-sig')
REPORT_SCRIPT_HASH = "'sha256-" + b64encode(sha256(LAYOUT_JS.encode()).digest()).decode() + "'"


def companion(name, kind):
    return f'{kind}.json' if name == 'report.html' else f'{Path(name).stem}-{kind}.json'


def pair_link(pair, label=None):
    return f'<a href="#full-{h(pair["id"])}">{h(label or pair["citing"]["title"])} ↗</a>'


def report_sections(results):
    if scored_works(results):
        return SECTIONS[:2] + [('selection', '代表作综合影响力')] + SECTIONS[2:]
    return SECTIONS


def section(anchor, content):
    label = '代表作综合影响力' if anchor == 'selection' else dict(SECTIONS)[anchor]
    return f'<section id="{anchor}"><h2>{label}</h2>{content}</section>'


def metrics(items):
    return '<div class="metrics">' + ''.join(f'<div class="metric"><strong>{h(value)}</strong>{h(label)}<small>{h(note)}</small></div>'
                                              for value, label, note in items) + '</div>'


def percent(n, total, digits=1):
    return f'{n / total:.{digits}%}' if total else '—'


def filter_link(field, value, label):
    return f'<a href="#all14" data-filter="{field}" data-value="{h(value)}">{h(label)} ↗</a>'


def local_link(path, label):
    return f'<a href="{h(path)}">{h(label)} ↗</a>'


def external_link(url, label, checks, snapshot=None):
    status = checks.get(url, {})
    if status.get('ok'):
        return f'<a href="{h(status["url"])}" target="_blank" rel="noopener noreferrer">{h(label)} ↗</a>'
    if snapshot:
        return local_link(snapshot, '身份依据快照') + f' <small>在线访问{"未通过" if status else "未核验"}</small>'
    return f'<small>{h(label)}在线访问{"未通过" if status else "未核验"}</small>'


def marks_for(pair, editorial):
    body = pair['approved'].get('body')
    if body:
        verdict = body['verdict']
        for evidence_id in verdict['ids']:
            if evidence_id in editorial:
                return editorial[evidence_id]
        return USES[verdict['use']], '', positive_finding(pair)
    return '未通过验收', '', positive_finding(pair)


def evaluate_pairs(pairs, table):
    quotes = []
    by_pair = defaultdict(list)
    for pair in pairs:
        audit = pair.get('evaluation_attribution') or {}
        reviews = audit.get('quotation_reviews', [])
        for index, finding in enumerate((pair.get('assessment') or {}).get('findings', [])):
            shown = presentation(finding, audit, table['evidence'])
            review = next((r for r in reviews if r['id'] == finding['id'] and r['candidate'] == finding['quote']
                           and not r.get('pending_attribution')), None)
            kind = 'limitation' if finding['polarity'] == 'limitation' else review['kind'] if review else 'unreviewed'
            e = table['evidence'][shown['id']]
            item = dict(shown, semantic_kind=kind, pair_id=pair['id'], citing=pair['citing']['title'], target=pair['target']['title'],
                        source_url=e['source_url'], page=e.get('page'), snapshot=e['snapshot'], context=e['context'],
                        anchor=f'evaluation-{pair["id"]}-{index}',
                        sha256=Path(e['snapshot']).stem)
            quotes.append(item)
            by_pair[pair['id']].append(item)
    return quotes, by_pair


def attribution_pending(pair):
    audit = pair.get('evaluation_attribution') or {}
    return any(r.get('decision') == 'uncertain' for r in audit.get('reviews', [])) or any(
        r.get('pending_attribution') for r in audit.get('quotation_reviews', []))


def shared_authors(pair):
    citing = {a['id'] for a in pair['citing']['authors'] if a.get('id')}
    target = {a['id'] for a in pair['target']['authors'] if a.get('id')}
    return bool(citing & target)


def voice(pair, item, evidence):
    return (f'<div class="voice"><div class="flag">{h(KINDS.get(item["semantic_kind"], "评价线索"))}</div>'
            f'<h3>{pair_link(pair)}</h3><p class="note">代表作 · {h(pair["target"]["title"])}</p>'
            f'<blockquote>{h(item["quote"])}</blockquote><p>{h(item["text"])}</p>'
            f'<footer><a class="evidence-ref" href="#{h(item["anchor"])}">{h(item["id"])}</a> · '
            f'{source_link(evidence[item["id"]])}</footer></div>')


def event_label(key):
    return {'read_span': '扩读上下文', 'find_open_version': '换公开版本', 'fetch_fulltext': '获取全文',
            'locate_citation': '定位正文引文', 'lookup_official': '核验官方身份', 'stop': '停止补查',
            'submit': '提交初判', 'approve': '通过', 'narrow': '收窄结论',
            'needs_more': '要求补证', 'reject': '拒绝'}.get(key, key or '')


def events_for(pair, events):
    parts = []
    names = {'decision': '智能体决策', 'tool_result': '工具返回', 'program_verdict': '程序验收',
             'verdict': '模型裁决', 'identity_scan_completed': '身份扫描完成', 'quotation_review': '引句复核',
             'independent_evaluation': '独立评价', 'skill_applied': '应用核查规则',
             'action_redirect': '改派动作', 'evidence_rotation': '证据轮换',
             'actions_exhausted': '可用来源耗尽', 'model_blocked': '模型请求中止',
             'located_stop_review': '停止前补做验收', 'recheck_requested': '请求重新核查'}
    for role, label in (('body', '正文'), ('identity', '身份')):
        lines = []
        for event in events.get(pair['checks'][role].get('task_id'), []):
            if event['kind'] not in names:
                continue
            data = event.get('data') or {}
            action = data.get('action') or data.get('tool') or data.get('decision') or ''
            result = data.get('result')
            error = result.get('error') if isinstance(result, dict) else ''
            trigger = data.get('trigger') or ''
            explanation = data.get('reason') or data.get('text') or error or ''
            lines.append(f'<li>事件 {event["seq"]} · {names[event["kind"]]} {h(event_label(action))}'
                         f'<small>{h(explanation)} {h(trigger)}</small></li>')
        if lines:
            parts.append(f'<h4>{label}</h4><ol class="event-list">{"".join(lines)}</ol>')
    return '<details><summary>智能体动作与裁决过程</summary>' + ''.join(parts) + '</details>' if parts else ''


def author_section(scholars, pairs, uses, images, checks, substantial):
    cards, details = [], []
    sorted_scholars = sorted(scholars.items(), key=lambda row: row[1]['author']['name'])
    for i, (key, entry) in enumerate(sorted_scholars, 1):
        author = entry['author']
        name = " ".join(reversed(author["name"].split(", ")))
        anchor = f'author-{i}'
        evidence = list(entry['evidence'].values())
        titles = ' · '.join(dict.fromkeys(e['title'] for e in evidence))
        photo = images.get(key)
        if photo and not checks.get(photo[1], {}).get('ok'):
            photo = None
        cards.append(researcher(name, titles, f'共同署名 {len(entry["pairs"])} 对引用', anchor, photo))
        sources = []
        for e in evidence:
            source = external_link(e["source_url"], "身份依据", checks, e["snapshot"])
            if checks.get(e["source_url"], {}).get("ok"):
                source += "　" + local_link(e["snapshot"], "保存的原始来源")
            links = '；'.join(e.get('identity_link') or [])
            sources.append(f'<li><strong>{h(e["title"])}</strong> · {source} · '
                           f'<a class="evidence-ref" href="#{h(e["id"])}">{h(e["id"])}</a>'
                           f'<p>论文署名第 {h(e.get("author_slot"))} 位 · 官方来源第 {h(e.get("official_page", 1))} 页</p>'
                           f'<p class="note">{h(links or "按已通过验收的署名关联证据匹配")}</p></li>')
        profile = author_profile(author)
        profile_link = external_link(profile, '作者档案', checks) if profile else '<small>未登记独立作者档案</small>'
        hits = [p for p in pairs if p['id'] in entry['pairs']]
        items = []
        for pair in hits:
            ids = {identifier(a.get('id')) for a in pair['citing']['authors'] if a.get('id')}
            orcids = {identifier(a.get('orcid')) for a in pair['citing']['authors'] if a.get('orcid')}
            basis = ('作者编号匹配' if identifier(author.get('id')) in ids else
                     'ORCID 匹配' if identifier(author.get('orcid')) in orcids else '该论文署名已单独核验')
            badge = '<span class="tag14">有实质正向证据</span>' if pair['id'] in substantial else ''
            items.append(f'<li>{pair_link(pair)} · {h(USES[uses[pair["id"]]])} · {h(basis)} {badge}</li>')
        details.append(f'<details id="{anchor}"><summary>{h(name)} · {h(titles)} · {len(hits)} 对</summary>'
                       f'<p>{profile_link}</p><h4>身份核验依据</h4><ul class="identity-sources">{"".join(sources)}</ul>'
                       f'<h4>施引论文与署名匹配</h4><ul class="identity-papers">{"".join(items)}</ul></details>')
    count = len({p['id'] for p in pairs if p['id'] in substantial and
                 any(p['id'] in entry['pairs'] for entry in scholars.values()) and not shared_authors(p)})
    note = (f'排除双方有共同作者的情况后，知名学者署名与实质正向证据同现 {count} 对。'
            '署名证明参与论文，正文评价归于论文团队。')
    if not cards:
        return '<p>本次尚未核实符合条件的知名引用学者。</p><p class="note">' + note + '</p>'
    return '<div class="people">' + ''.join(cards) + '</div><p class="note">' + note + '</p>' + ''.join(details)


def work_cards(results, pairs, uses, substantial, findings):
    cards = []
    for i, group in enumerate(results['groups'], 1):
        work = group['representative']
        wid = work['id']
        hits = [p for p in pairs if p['target']['id'] == wid]
        counts = Counter(uses[p['id']] for p in hits)
        candidates = sorted((p for p in hits if p['id'] in substantial),
                            key=lambda p: uses[p['id']] not in SOLID)
        examples = []
        for pair in candidates[:2]:
            approved = pair['approved'].get('body')
            evaluation = next((q for q in findings[pair['id']] if q['semantic_kind'] in DIRECT), None)
            if uses[pair['id']] in SOLID and approved:
                verdict = approved['verdict']
                label, conclusion = USES[verdict['use']], verdict['text']
                sources = ' '.join(f'<a class="evidence-ref" href="#{h(eid)}">{h(eid)}</a>' for eid in verdict['ids'])
            elif evaluation:
                label, conclusion = KINDS[evaluation['semantic_kind']], evaluation['text']
                sources = f'<a class="evidence-ref" href="#{h(evaluation["anchor"])}">{h(evaluation["id"])}</a>'
            elif approved:
                verdict = approved['verdict']
                label, conclusion = '明确正面评价', verdict['text']
                sources = ' '.join(f'<a class="evidence-ref" href="#{h(eid)}">{h(eid)}</a>' for eid in verdict['ids'])
            else:
                continue
            examples.append(f'<li><span class="tag14">{h(label)}</span> {pair_link(pair)}'
                            f'<p>{h(conclusion)}</p>{sources}</li>')
        segments = ''.join(f'<i style="width:{percent(counts[t], len(hits))};background:{COLORS[t]}"></i>'
                           for t in ORDER if counts[t])
        legend = ''.join(f'<span><i style="background:{COLORS[t]}"></i>{h(USES[t])} {counts[t]}</span>'
                         for t in ORDER if counts[t])
        if examples:
            findings_html = f'<ul class="work-preview">{"".join(examples)}</ul>'
            if work.get('representative_impact'):
                findings_html = (f'<details class="work-example-details"><summary>查看 {len(examples)} 条正向证据示例</summary>'
                                 f'{findings_html}</details>')
        elif counts['missing'] == len(hits):
            findings_html = '<p class="note">本轮尚无已通过用途验收的正文记录。</p>'
        else:
            findings_html = '<p class="note">已核查材料中未确认实质正向影响。</p>'
        selection_detail = representative_impact_details(work)
        if not selection_detail:
            selection_detail = f'<p class="note">{h(work.get("selection_reason") or "入选依据见选文记录。")} {h(group.get("error"))}</p>'
        elif group.get('error'):
            selection_detail += f'<p class="note">{h(group["error"])}</p>'
        cards.append(f'<article class="work-card" id="work-{i}"><div class="work-card-header"><p class="note">{h(work.get("year"))}</p>'
                     f'<h3>{link(work.get("source_url") or wid, work["title"])}</h3></div>'
                     f'<div class="work-card-selection">{selection_detail}</div>'
                     f'<div class="work-card-citations"><p>纳入 <b>{len(hits)}</b> 对 · 正文验收 <b>{len(hits)-counts["missing"]}</b> 对'
                     f' · 实质正向 <b>{sum(p["id"] in substantial for p in hits)}</b> 对</p>'
                     f'<div class="segments" aria-hidden="true">{segments}</div><div class="legend">{legend}</div></div>'
                     f'<div class="work-card-footer">{findings_html}'
                     f'{filter_link("work14", wid, f"查看全部 {len(hits)} 对引用")}</div></article>')
    return '<div class="work-grid">' + ''.join(cards) + '</div>' if cards else '<p>本轮暂无入选代表作。</p>'


def filters(results):
    def select(id_, label, options):
        return f'<label>{label}<select id="{id_}">' + ''.join(f'<option value="{h(v)}">{h(t)}</option>' for v, t in options) + '</select></label>'
    all_works = [(g['representative']['id'], g['representative']['title']) for g in results['groups']]
    return ('<div class="filter-bar">' + select('work14', '代表作', [('', '全部代表作'), *all_works])
            + select('use14', '主要用途', [('all', '全部用途'), *[(t, USES[t]) for t in ORDER]])
            + select('eval14', '评价状态', [('all', '全部评价'), ('positive', '肯定线索'), ('limit', '含限制条件'), ('uncertain', '评价归因待复核')])
            + select('author14', '作者身份', [('all', '全部身份'), ('fellow', '已核实头衔或荣誉'), ('co', '双方有共同作者'), ('both', '署名与肯定线索同现')])
            + '</div><label>关键词<input id="query14" placeholder="搜索论文、作者、原句或证据编号" aria-label="关键词"></label>'
              '<div class="filter-actions"><span id="total14" aria-live="polite"></span><button id="reset14">清除筛选</button></div>')


def scope_section(results, config, photo):
    identity = results['identity']
    person = identity['person']
    name = person['name']
    home = identity.get('homepage') or {}
    profile = link(home.get('url'), '学者主页')
    if home.get('snapshot'):
        profile += ' ' + local_link(home['snapshot'], '主页快照')

    def years(key):
        values = config.get(key) or ()
        return '–'.join(map(str, values)) or '未记录'

    def rule(key):
        value = config.get(key)
        return {'cited': '数据库被引量降序', 'year': '发表年份降序',
                'citation_impact': '被引量与辅助影响力综合排序'}.get(value, value or '未记录')

    fixed = bool(config.get('campus_sample'))
    representative = '按预置论文编号核对署名' if fixed else rule('representative_rule')
    if fixed and any(g['representative'].get('representative_impact') for g in results['groups']):
        representative = '历史代表作清单 · 综合影响力评分'
    citing = '按预置施引论文编号核对直接引用关系' if fixed else rule('candidate_rule')
    fields = [
        ('代表作年份', years('work_years')), ('施引论文年份', years('citation_years')),
        ('文献来源', {'openalex': 'OpenAlex', 'semantic_scholar': 'Semantic Scholar'}.get(config.get('source'), config.get('source'))),
        ('代表作筛选', representative), ('施引论文筛选', citing),
        ('检索与核查上限', f'发表记录 {config.get("publication_scan", "—")} 条，每篇代表作扫描 {config.get("candidate_scan", "—")} 条、核查 {config.get("candidates_per_work", "—")} 对' if not fixed else f'固定清单，本轮纳入 {len(results["groups"])} 篇代表作'),
        ('调用预算', ' / '.join(f'{label} {config.get(key, "—")}' for label, key in
                                  [('网络', 'network_budget'), ('工具', 'tool_budget'), ('模型', 'model_budget')])),
        ('单任务步数上限', f'正文 {config.get("body_max_steps", config.get("max_steps", "—"))} 步 / 身份 {config.get("max_steps", "—")} 步'),
    ]
    rows = ''.join(f'<div><dt>{h(label)}</dt><dd>{h(value)}</dd></div>' for label, value in fields)
    focus = f'<p class="muted">关注方向 · {h(config["focus"])}</p>' if config.get('focus') else ''
    return (f'<div class="subject">{avatar(name, photo)}<div><p class="subject-kicker">CiteTrace <span>学术影响力调研</span></p>'
            f'<h1>{h(name)}</h1><p class="muted">{h(person.get("affiliation") or "机构未登记")} · '
            f'{h(identity.get("author_id"))}</p><div class="subject-links">{profile}</div></div></div>'
            f'<dl class="scope-fields">{rows}</dl>{focus}'
            f'<p class="note">{h(identity.get("rule"))} '
            f'{local_link("effective-config.json", "运行输入")} · {local_link("catalog.json", "选文记录")}</p>')


def topic_chart(id_, title, works, tone):
    counts = Counter()
    tagged = 0
    for work in works:
        labels = list(dict.fromkeys(t for t in work.get('topics', []) or [] if t))
        if not labels:
            continue
        tagged += 1
        counts.update(labels)
    bars = ''.join(f'<li><div><span title="{h(label)}">{h(TRANSLATIONS.get(label, label))}</span>'
                   f'<strong>{count} 篇</strong></div><div class="track" aria-hidden="true">'
                   f'<i style="width:{100 * count / max(1, tagged):.2f}%"></i></div></li>'
                   for label, count in counts.most_common(6))
    plot = f'<ol>{bars}</ol>' if bars else '<p class="note">本轮未取得数据库主题标签。</p>'
    return (f'<figure class="topic-chart {tone}" id="{id_}"><figcaption>{h(title)}</figcaption>'
            f'<p class="note">{tagged} / {len(works)} 篇有主题标签</p>{plot}'
            '<p class="note">条长按有标签论文数计算。每篇可属于多个主题，展示最多六项。</p></figure>')


def graph_section(results, pairs, uses, membership, scholars, explicit):
    works = [dict(id=g['representative']['id'], title=g['representative']['title']) for g in results['groups']]
    if not works or not pairs:
        return '<p>本轮暂无可展示的引用关系。</p>'
    people = {key: {'name': entry['author']['name'], 'anchor': f'author-{index}'}
              for index, (key, entry) in enumerate(sorted(scholars.items(), key=lambda row: row[1]['author']['name']), 1)}
    records = [{'work': p['target']['id'], 'title': p['citing']['title'], 'id': p['id'],
                'use': uses[p['id']], 'positive': p['id'] in explicit,
                'people': sorted(membership[p['id']])} for p in pairs]
    records.sort(key=lambda r: (not bool(r['people']), not r['positive'], r['use'] not in SOLID))
    data = h(json.dumps({'records': records, 'people': people, 'uses': USES}, ensure_ascii=False))
    work_options = ''.join(f'<option value="{h(work["id"])}">{h(work["title"])}</option>' for work in works)
    use_options = ''.join(f'<option value="{h(value)}">{h(label)}</option>' for value, label in USES.items())
    return (f'<div id="citation-graph" data-content="{data}"><div class="graph-controls">'
            f'<label>代表作<select id="graph-work">{work_options}</select></label>'
            '<label>关系<select id="graph-kind"><option value="all">全部用途</option>'
            '<option value="positive">明确正向评价</option><option value="scholar">已核实知名学者参与</option>'
            f'{use_options}</select></label></div>'
            '<div class="graph-legend"><span>代表作 → 施引论文</span><span class="graph-positive">明确正向评价</span>'
            '<span class="graph-person">已核实署名</span></div>'
            '<div class="graph-frame"><svg class="graph-edges" aria-hidden="true"></svg><div id="graph-nodes"></div></div>'
            '<div class="graph-footer"><span id="graph-status" class="note" aria-live="polite"></span>'
            '<button id="graph-more" type="button" hidden>显示更多</button></div>'
            '<noscript><p>启用 JavaScript 可筛选图谱。<a href="#all14">查看逐篇证据</a></p></noscript></div>')


def coverage_section(results, pairs, uses, substantial, limitations, events):
    n = len(pairs)
    body = {p['id']: p['checks']['body'] for p in pairs}
    counts = Counter()
    for pid, check in body.items():
        if uses[pid] != 'missing' and uses[pid] != 'unclear':
            counts['已核查，未发现实质正向内容'] += pid not in substantial
        if not check.get('versions'):
            counts['未取得全文，用途未知'] += 1
        elif not check.get('located'):
            counts['取得全文，未定位正文引文'] += 1
        elif uses[pid] == 'missing':
            counts['已定位正文，尚未通过用途验收'] += 1
        if uses[pid] == 'unclear':
            counts['已验收原文，用途仍待确认'] += 1
    counts['含局限评价'] = len(limitations)
    counts['背景提及'] = sum(use == 'background' for use in uses.values())
    screening = Counter(c['status'] for group in results['groups'] for c in group.get('candidates', []))
    failed_retrievals = sum(bool(group.get('error')) for group in results['groups'])
    failures = defaultdict(set)
    patterns = (
        ('限流或服务额度', r'429|402|432|限流|额度|too many requests|rate limit|quota'),
        ('全文下载或连接失败', r'下载|连接|超时|timeout|connect|download|HTTP (?:4\d\d|5\d\d)'),
        ('全文解析失败', r'解析|扫描件|乱码|提取失败|pdfstream|malformed pdf|no readable text'),
    )
    for p in pairs:
        check = body[p['id']]
        details = [check.get('reason') or '', *check.get('issues', [])]
        for event in events.get(check.get('task_id'), []):
            result = event.get('data', {}).get('result')
            if isinstance(result, dict) and result.get('error'):
                details.append(result['error'])
        for label, pattern in patterns:
            if any(re.search(pattern, str(detail), re.I) for detail in details):
                failures[label].add(p['id'])
    rows = lambda data: ''.join(f'<tr><th scope="row">{h(label)}</th><td>{h(value)}</td></tr>' for label, value in data)
    flow = [('纳入配对', n), ('取得全文', sum(bool(c.get('versions')) for c in body.values())),
            ('定位到正文引文', sum(bool(c.get('located')) for c in body.values())),
            ('正文验收通过', sum(use != 'missing' for use in uses.values()))]
    stages = ''.join(f'<li><div><span>{h(label)}</span><strong>{count} / {n}</strong></div>'
                     f'<div class="track" aria-hidden="true"><i style="width:{100 * count / max(1, n):.2f}%"></i></div></li>'
                     for label, count in flow)
    screening_rows = rows(sorted(screening.items())) or '<tr><td>本轮无候选筛选明细。</td></tr>'
    return (f'<div class="coverage-grid"><div class="topic-chart"><h3>调查覆盖漏斗</h3><ol>{stages}</ol>'
            '<p class="note">分母为实际纳入的引用配对数。</p></div>'
            f'<div class="metric-panel"><h3>核查状态与引用性质</h3><table class="audit-table"><tbody>{rows(counts.items())}</tbody></table>'
            '<p class="note">背景提及和局限可能与其他状态重叠。背景或负向比较仅按实际内容记录。</p></div></div>'
            f'<div class="coverage-grid"><div class="metric-panel"><h3>筛选记录</h3><table class="audit-table"><tbody>{screening_rows}</tbody></table>'
            f'<p class="note">施引目录检索出错的代表作 {failed_retrievals} 篇 · {local_link("catalog.json", "候选与筛选理由")}</p></div>'
            f'<div class="metric-panel"><h3>技术限制</h3><table class="audit-table"><tbody>'
            f'{rows((label, f"{len(failures[label])} 对") for label, _ in patterns)}</tbody></table>'
            '<p class="note">按正文任务中记录过的错误归类，同一配对可能重复计入。重试成功的配对可进入结论；'
            '未解决的缺口限制本次覆盖。验收通过率反映核查进度。</p></div></div>')


def process_section(state, results, pairs, events, name, evidence_file):
    example = None
    best = 0
    for pair in pairs:
        for role, check in pair['checks'].items():
            trace = events.get(check.get('task_id'), [])
            for i, event in enumerate(trace):
                data = event['data']
                action = data.get('action')
                if event['kind'] != 'decision' or action not in {'read_span', 'find_open_version', 'lookup_official', 'stop', 'submit'}:
                    continue
                followup = next((e for e in trace[i + 1:] if e['kind'] == 'verdict'), None)
                score = 4 if action == 'submit' and followup and followup['data'].get('decision') == 'narrow' else (
                    3 if action in {'read_span', 'find_open_version', 'lookup_official'} and followup else
                    2 if action == 'stop' and data.get('reason') else 0)
                if score > best:
                    best, example = score, (pair, role, trace, i, followup)
    case = '<p>本轮暂无可展示的证据触发决策。可查阅运行记录。</p>'
    if example:
        pair, role, trace, i, followup = example
        decision = trace[i]
        nearby = next((e for e in reversed(trace[:i]) if e['kind'] == 'tool_result'), None)
        prior = f'事件 {nearby["seq"]} · {event_label(nearby["data"].get("tool"))}' if nearby else '此前已获得的取证记录'
        decision_data = decision['data']
        approved = pair['approved'].get(role)
        outcome = (followup['data'].get('text') or followup['data'].get('reason')) if followup else pair['checks'][role].get('reason')
        evidence_ids = approved['verdict']['ids'] if approved else []
        steps = [('中间证据', prior), ('系统动作及理由', f'事件 {decision["seq"]} · {event_label(decision_data.get("action"))}。'
                 + (decision_data.get('reason') or '未登记理由')),
                 ('裁决结果', f'事件 {followup["seq"]} · {event_label(followup["data"].get("decision"))}。{outcome or ""}'
                  if followup else outcome or '尚无通过验收的主张')]
        references = ' '.join(f'<a class="evidence-ref" href="#{h(eid)}">{h(eid)}</a>' for eid in evidence_ids)
        case = (f'<div class="decision-card"><h3>证据触发的自主决策</h3><p>{pair_link(pair)}</p><ol>'
                + ''.join(f'<li><strong>{label}</strong><p>{h(text)}</p></li>' for label, text in steps)
                + f'</ol>{references}</div>')
    summaries = ''.join(f'<details class="trace-case" id="trace-{h(pair["id"])}"><summary>{h(pair["citing"]["title"])}</summary>'
                        f'<p>{pair_link(pair, "返回引用及证据")}</p>{events_for(pair, events)}</details>'
                        for pair in pairs if any(events.get(c.get('task_id')) for c in pair['checks'].values()))
    full_logs = [(evidence_file, '证据表 JSON'), (companion(name, 'summary'), '结果汇总'), (companion(name, 'coverage'), '覆盖统计'),
                 (companion(name, 'link-check'), '链接核查'), ('effective-config.json', '运行输入'),
                 ('catalog.json', '候选清单'), ('events.json', '决策记录'), ('actions.json', '调用记录'),
                 ('failures.json', '失败记录'), ('verdicts.json', '裁决记录'), ('revisions.json', '修订理由与记录')]
    if (state.root / 'original' / 'report.html').is_file():
        full_logs.append(('original/report.html', '原始系统报告'))
    detail = f'<details class="trace-list"><summary>展开逐篇过程记录</summary>{summaries}</details>' if summaries else ''
    return case + detail + '<div class="downloads">' + ''.join(local_link(path, label) for path, label in full_logs) + '</div>'

def render_impact_report(state, results, config, table, events, name, evidence_file, editorial, images, checks):
    pairs = table['pairs']
    by_id = {p['id']: p for p in pairs}
    scholars, membership = scholar_index(results, table, config)
    marks = {p['id']: marks_for(p, editorial) for p in pairs}
    uses = {p['id']: p['approved']['body']['verdict']['use'] if 'body' in p['approved'] else 'missing' for p in pairs}
    counts = Counter(uses.values())
    quotes, findings = evaluate_pairs(pairs, table)
    n = len(pairs)
    solid = sum(counts[t] for t in SOLID)
    positive = {p['id'] for p in pairs if any(q['polarity'] == 'positive' for q in findings[p['id']])}
    limitations = {p['id'] for p in pairs if any(q['polarity'] == 'limitation' for q in findings[p['id']])}
    direct = [q for q in quotes if q['semantic_kind'] in DIRECT]
    explicit = {q['pair_id'] for q in direct}
    explicit.update(p['id'] for p in pairs if not p.get('assessment') and
                    (p['approved'].get('body') or {}).get('verdict', {}).get('evaluation') == 'positive')
    substantial = explicit | {pid for pid, use in uses.items() if use in SOLID}
    pending = {p['id'] for p in pairs if attribution_pending(p)}
    summary = dict(teacher=results['identity']['person']['name'], pairs=n, by_use=dict(counts), body_accepted=n-counts['missing'],
                   independent_evaluations=sum((p.get('assessment') or {}).get('status') in {'confirmed','none','uncertain'} for p in pairs),
                   positive_signals=len(positive), limitation_pairs=len(limitations), pending_attribution=len(pending),
                   scholar_count=len(scholars), distinct_citing_papers=len({p['citing']['id'] for p in pairs}),
                   positive_with_scholar_excluding_shared=sum(p['id'] in positive and bool(membership[p['id']]) and not shared_authors(p) for p in pairs),
                   budget_stops=sum(any(c.get('status') == 'stopped' and any(t in (c.get('reason') or '') for t in ('预算','步数')) for c in p['checks'].values()) for p in pairs),
                   links_checked=len(checks), links_available=sum(c['ok'] for c in checks.values()))
    state.emit(companion(name, 'summary'), summary)
    state.emit(companion(name, 'quotes'), quotes)
    state.emit(companion(name, 'link-check'), checks)
    report = summary
    overview = f'<p class="impact-lead">{len(results["groups"])} 篇代表作 · {report["distinct_citing_papers"]} 篇不同施引论文 · {n} 对引用关系</p>'
    overview += metrics([(n, '逐对核查', f'正文验收 {report["body_accepted"]}/{n}'), (len(positive), '肯定线索候选', '按引用对计'),
                         (solid, '采用、复用或扩展', percent(solid, n)), (len(scholars), '已核实头衔或荣誉的署名学者', '按作者档案合并')])
    overview += f'<p>本轮系统判定 {solid} 对为方法采用、资源复用或研究扩展，{counts["comparison"]} 对为实验比较，{counts["background"]} 对为背景提及。正文验收率 {percent(report["body_accepted"], n, 2)}。</p>'
    overview += selection_overview(results)
    selection = selection_ranking(results)
    selected_works = [g['representative'] for g in results['groups']]
    citing_works = {p['citing']['id']: p['citing'] for p in pairs}
    distribution = ('<div class="double">'
                    + topic_chart('topics', '代表作研究主题', selected_works, 'target-topics')
                    + topic_chart('impact-topics', '施引论文研究主题', list(citing_works.values()), 'citing-topics') + '</div>')
    usage = metrics([(solid, '采用、复用或扩展', percent(solid, n)), (solid+counts['comparison'], '含实验比较的非背景引用', percent(solid+counts['comparison'], n))])
    for use in ORDER:
        usage += f'<div class="use-row">{filter_link("use14", use, USES[use])}<span class="track"><i style="width:{100*counts[use]/max(1,n):.2f}%;background:{COLORS[use]}"></i></span><strong>{counts[use]} 对 · {percent(counts[use], n)}</strong></div>'
    usage += '<p class="note">引用意图与用途按配对统计。引用用途和评价分别判定。</p>'
    authors = author_section(scholars, pairs, uses, images, checks, substantial)
    evaluations = metrics([(len(positive), '肯定线索候选', '按引用对计'), (len({q['pair_id'] for q in direct}), '直接／共同肯定或正向比较', '语义复核'),
                           (len(limitations), '含局限评价', '按引用对计'), (len(pending), '评价归因待复核', '保留复核记录')])
    evaluations += '<h3>肯定评价与正向实验比较</h3>'
    evaluations += '<div class="grid">' + ''.join(voice(by_id[q['pair_id']], q, table['evidence']) for q in direct[:2]) + '</div>' if direct else '<p>本轮未发现此类可展示的评价。</p>'
    other = [q for q in quotes if q['polarity'] == 'positive' and q['semantic_kind'] not in DIRECT]
    for title, items in [('更多肯定评价', direct[2:]), ('原作结果转述、综述及待核线索', other), ('局限性评价', [q for q in quotes if q['polarity'] == 'limitation'])]:
        evaluations += f'<h3>{title}</h3>'
        for q in items:
            evaluations += f'<details><summary>{h(KINDS.get(q["semantic_kind"], "评价线索"))} · {h(q["citing"])}</summary>{voice(by_id[q["pair_id"]], q, table["evidence"])}</details>'
        if not items:
            evaluations += '<p>本轮无此类评价记录。</p>'
    evaluations += f'<p class="note">{local_link(companion(name,"quotes"),"原句、上下文与快照索引")}</p>'
    works = work_cards(results, pairs, uses, substantial, findings)
    network = graph_section(results, pairs, uses, membership, scholars, explicit)
    events_by_task = defaultdict(list)
    for event in events:
        events_by_task[event.get('task')].append(event)
    coverage_html = coverage_section(results, pairs, uses, substantial, limitations, events_by_task)
    records = [filters(results)]
    for p in pairs:
        pid = p['id']
        tags = [uses[pid]]
        for flag, condition in [('positive', pid in positive), ('limit', pid in limitations), ('uncertain', pid in pending),
                                ('fellow', bool(membership[pid])), ('co', shared_authors(p)), ('both', pid in positive and bool(membership[pid]))]:
            if condition: tags.append(flag)
        badges = ''.join(f'<span class="tag14">{h(label)}</span>' for tag, label in [('positive','肯定线索'),('limit','有条件或局限'),('co','双方有共同作者'),('uncertain','评价归因待复核')] if tag in tags)
        records.append(f'<details class="row14" id="full-{h(pid)}" data-tags="{h(" ".join(tags))}" data-work="{h(p["target"]["id"])}">'
                       f'<summary><span class="tag14">{h(marks[pid][0])}</span>{badges} {h(p["citing"]["title"])} · {h(p["citing"].get("year"))}</summary>'
                       f'<p>{link(p["citing"].get("source_url"),"施引论文档案")} <span class="evidence-id">证据对 {h(pid)}</span></p>'
                       f'<p>引用了 {link(p["target"].get("source_url") or p["target"]["id"],p["target"]["title"])}</p>')
        records.append('<details><summary>作者档案与署名顺序</summary><ol>' + ''.join(f'<li>{link(author_profile(a),a["name"])} · {h(", ".join(a.get("affiliations") or []))}</li>' for a in p['citing']['authors']) + '</ol></details>')
        for key in sorted(membership[pid]):
            records.append(f'<p><small>已核实学者署名 · {h(scholars[key]["author"]["name"])}</small></p>')
        if any(events_by_task.get(c.get('task_id')) for c in p['checks'].values()):
            records.append(f'<p><a href="#trace-{h(pid)}">查看这对引用的过程记录 ↗</a></p>')
        identity = p['approved'].get('identity')
        external = not identity or not excluded_author(identity['evidence'][0]['author'],results['identity'],config)
        records.append(pair_detail(p,results,table,marks[pid],external_identity=external)+'</details>')
    process = process_section(state, results, pairs, events_by_task, name, evidence_file)
    title = h(results['identity']['person']['name'])
    content = {'scope': scope_section(results, config, images.get('target')), 'overview': overview,
               'selection': selection, 'distribution': distribution, 'uses': usage, 'authors': authors,
               'edition': evaluations, 'works': works, 'network': network, 'all14': ''.join(records),
               'coverage': coverage_html, 'decisions': process}
    active_sections = report_sections(results)
    nav = '<nav class="report-nav" aria-label="报告导航">' + ''.join(
        f'<a href="#{anchor}">{label}</a>' for anchor, label in active_sections) + '<a class="topic-shortcut" href="#topics">代表作主题</a></nav>'
    sections = ''.join(section(anchor, content[anchor]) for anchor, _ in active_sections[1:])
    page = ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta name="citetrace-report-format" content="impact-v2">'
            f'<title>{title} · 学术影响力调查</title><style>{CSS}\n{LAYOUT_CSS}</style></head><body><main>'
            f'{section("scope", content["scope"])}{nav}{sections}</main><script>{LAYOUT_JS}</script></body></html>')
    atomic_write(state.root/name, page.encode('utf-8'))
