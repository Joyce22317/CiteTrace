"""Render the full impact-report layout from the current run's evidence table."""
from collections import Counter, defaultdict
from pathlib import Path
from base64 import b64encode
from hashlib import sha256

from .portrait import avatar, cover, frequencies, researcher, topics, TRANSLATIONS
from .quotation import presentation
from .report import CSS, USES_CN, h, link, pair_detail, positive_finding, source_link
from .report_scholars import author_profile, excluded_author, scholar_index
from .state import atomic_write
from .visuals import audit_trace, citation_map, funnel

SECTIONS = [('overview', '学术影响力总览'), ('distribution', '研究方向与学术影响力分布'),
            ('uses', '全量引用用途分析'), ('authors', '引用论文中的知名学者'),
            ('edition', '学术评价与论文原声'), ('works', '代表作的学术影响力'),
            ('cases', '重点学术影响案例'), ('network', '引用关系图谱'),
            ('coverage', '调查范围与核查完整性'), ('all14', '全量引用记录与逐篇证据'),
            ('decisions', '调查方法与局限')]
USES = USES_CN | {'missing': '未通过验收', 'comparison': '实验比较', 'unclear': '用途待定'}
ORDER = (*USES_CN, 'missing')
SOLID = {'method_adoption', 'resource_reuse', 'extension'}
DIRECT = {'direct', 'joint', 'comparison'}
KINDS = {'direct': '直接肯定', 'joint': '共同肯定', 'comparison': '正向实验比较',
         'reported': '原作结果转述', 'table': '综述表格归纳', 'unclear': '评价语义待复核',
         'unreviewed': '评价线索', 'limitation': '局限性评价'}
COLORS = dict(zip(ORDER, ('#1b766d', '#53a18a', '#9bcab7', '#6d8ba5', '#b4c5d1', '#b99a64', '#ad795f')))
LAYOUT_CSS = Path(__file__).with_name('impact.css').read_text(encoding='utf-8-sig')
LAYOUT_JS = Path(__file__).with_name('impact.js').read_text(encoding='utf-8-sig')
REPORT_SCRIPT_HASH = "'sha256-" + b64encode(sha256(LAYOUT_JS.encode()).digest()).decode() + "'"


def companion(name, kind):
    return f'{kind}.json' if name == 'report.html' else f'{Path(name).stem}-{kind}.json'


def pair_link(pair, label=None):
    return f'<a href="#full-{h(pair["id"])}">{h(label or pair["citing"]["title"])} ↗</a>'


def section(anchor, content):
    return f'<section id="{anchor}"><h2>{dict(SECTIONS)[anchor]}</h2>{content}</section>'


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
        for finding in (pair.get('assessment') or {}).get('findings', []):
            shown = presentation(finding, audit, table['evidence'])
            review = next((r for r in reviews if r['id'] == finding['id'] and r['candidate'] == finding['quote']
                           and not r.get('pending_attribution')), None)
            kind = 'limitation' if finding['polarity'] == 'limitation' else review['kind'] if review else 'unreviewed'
            e = table['evidence'][shown['id']]
            item = dict(shown, semantic_kind=kind, pair_id=pair['id'], citing=pair['citing']['title'], target=pair['target']['title'],
                        source_url=e['source_url'], page=e.get('page'), snapshot=e['snapshot'], context=e['context'],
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
    first = next(iter(pair['citing']['authors']), {}).get('name') or '署名作者'
    return (f'<div class="voice"><div class="flag">{h(KINDS.get(item["semantic_kind"], "评价线索"))}</div>'
            f'<div class="by">{avatar(first)}<div><strong>{h(first)}</strong><small>第一署名 · 论文团队</small></div></div>'
            f'<h3>{h(pair["target"]["title"])}</h3><blockquote lang="en">{h(item["quote"])}</blockquote>'
            f'<p>{h(item["text"])}</p><footer>{pair_link(pair)} · {source_link(evidence[item["id"]])}</footer></div>')


def events_for(pair, events):
    parts = []
    names = {'decision': '智能体决策', 'tool_result': '工具返回', 'program_verdict': '程序验收',
             'verdict': '模型裁决', 'identity_scan_completed': '身份扫描完成', 'quotation_review': '引句复核',
             'independent_evaluation': '独立评价', 'skill_applied': '应用核查规则'}
    for role, label in (('body', '正文'), ('identity', '身份')):
        lines = []
        for event in events.get(pair['checks'][role].get('task_id'), []):
            if event['kind'] not in names:
                continue
            data = event.get('data') or {}
            action = data.get('action') or data.get('tool') or data.get('decision') or ''
            explanation = data.get('reason') or data.get('text') or ''
            lines.append(f'<li>事件 {event["seq"]} · {names[event["kind"]]} {h(action)}<small>{h(explanation)} {h(data.get("trigger"))}</small></li>')
        if lines:
            parts.append(f'<h4>{label}</h4><ol class="event-list">{"".join(lines)}</ol>')
    return '<details><summary>智能体动作与裁决过程</summary>' + ''.join(parts) + '</details>' if parts else ''


def author_section(scholars, pairs, uses, images, checks, summary):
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
            sources.append(f'<li>{h(e["title"])} · {source}</li>')
        profile = author_profile(author)
        profile_link = external_link(profile, '作者档案', checks) if profile else '<small>未登记独立作者档案</small>'
        hits = [p for p in pairs if p['id'] in entry['pairs']]
        details.append(f'<details id="{anchor}"><summary>{h(name)} · {h(titles)} · {len(hits)} 对</summary>'
                       f'<p>{profile_link}</p><ul>{"".join(sources)}</ul><ul>' + ''.join(
                           f'<li>{pair_link(p)}　{h(USES[uses[p["id"]]])}</li>' for p in hits) + '</ul></details>')
    note = (f'知名学者由已验收的头衔证据与作者编号或 ORCID 匹配。调研对象不计入知名引用学者。'
            f'署名证明参与论文研究，评价归于论文团队。排除双方有共同作者的情况后，署名身份与肯定线索同现 '
            f'{summary["positive_with_scholar_excluding_shared"]} 对。')
    if not cards:
        return '<p>本次尚未核实符合条件的知名引用学者。</p><p class="note">' + note + '</p>'
    return '<div class="people">' + ''.join(cards) + '</div><p class="note">' + note + '</p>' + ''.join(details)


def work_sections(results, pairs, uses, membership, scholars, marks):
    cards, cases, network = [], [], []
    for i, group in enumerate(results['groups'], 1):
        work = group['representative']
        wid = work['id']
        hits = [p for p in pairs if p['target']['id'] == wid]
        counts = Counter(uses[p['id']] for p in hits)
        notable = sorted(hits, key=lambda p: (uses[p['id']] not in SOLID, not marks[p['id']][2]))[:2]
        segments = ''.join(f'<i style="width:{percent(counts[t], len(hits))};background:{COLORS[t]}"></i>' for t in ORDER if counts[t])
        legend = ''.join(f'<span><i style="background:{COLORS[t]}"></i>{h(USES[t])} {counts[t]}</span>' for t in ORDER if counts[t])
        previews = ''.join(f'<li><b>{h(USES[uses[p["id"]]])}</b>{pair_link(p)}</li>' for p in notable)
        cards.append(f'<article class="work-card" id="work-{i}"><small>代表作 {i:02} · {h(work.get("year"))}</small>'
                     f'<h3>{link(work.get("source_url") or wid, work["title"])}</h3><p>{h(work.get("selection_reason"))} {h(group.get("error"))}</p>'
                     f'<small>检索 {h(group.get("retrieved"))} 条 · {h(group.get("relation"))}</small>'
                     f'<div class="mini-stats"><span><b>{len(hits)}</b>引用对</span><span><b>{len(hits)-counts["missing"]}</b>正文验收</span>'
                     f'<span><b>{sum(counts[t] for t in SOLID)}</b>实质采用／复用／扩展</span></div>'
                     f'<div class="segments">{segments}</div><div class="legend">{legend}</div><ul class="work-preview">{previews}</ul>'
                     f'{filter_link("work14", wid, f"查看全部 {len(hits)} 对引用")}</article>')
        branches = []
        for p in hits:
            anchor = 'full-' + p['id']
            people = [(scholars[key]['author']['name'], anchor) for key in sorted(membership[p['id']])]
            if not people:
                people = [(a['name'], anchor) for a in p['citing']['authors'][:2]]
            branches.append((p['citing']['title'], anchor, people, USES[uses[p['id']]], anchor))
        if branches:
            network.append(f'<details class="case-group"><summary>{h(work["title"])} · {len(hits)} 对</summary>'
                           + citation_map(results['identity']['person']['name'], work['title'], f'work-{i}', branches) + '</details>')
    for use in ORDER:
        hits = [p for p in pairs if uses[p['id']] == use]
        chosen = [p for p in hits if use in SOLID or marks[p['id']][2] or any(
            f['polarity'] == 'limitation' for f in (p.get('assessment') or {}).get('findings', []))]
        if use == 'comparison' and len(chosen) < 3:
            chosen += [p for p in hits if p not in chosen][:3-len(chosen)]
        if not chosen:
            continue
        lines = []
        for p in chosen:
            body = p['approved'].get('body')
            text = body['verdict']['text'] if body else p['checks']['body'].get('reason')
            lines.append(f'<div class="case-line">{pair_link(p)}<p>{h(text)}</p></div>')
        cases.append(f'<details class="case-group"><summary>{h(USES[use])} · 全量 {len(hits)} 对 · 重点 {len(chosen)} 对</summary>'
                     + ''.join(lines) + filter_link('use14', use, '浏览全部该类记录') + '</details>')
    return '<div class="work-grid">' + ''.join(cards) + '</div>', ''.join(cases), ''.join(network)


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
    selected_works = [g['representative'] for g in results['groups']]
    citing_works = {p['citing']['id']: p['citing'] for p in pairs}
    distribution = ('<div class="double">' + topics([{'status':'纳入','work':w} for w in selected_works], note='本轮入选代表作')
                    + topics([{'status':'纳入','work':w} for w in citing_works.values()], impact=True, note='同一施引论文只计一次') + '</div>')
    usage = metrics([(solid, '采用、复用或扩展', percent(solid, n)), (solid+counts['comparison'], '含实验比较的非背景引用', percent(solid+counts['comparison'], n))])
    for use in ORDER:
        usage += f'<div class="use-row">{filter_link("use14", use, USES[use])}<span class="track"><i style="width:{100*counts[use]/max(1,n):.2f}%"></i></span><strong>{counts[use]} 对 · {percent(counts[use], n)}</strong></div>'
    usage += '<p class="note">引用意图与用途按配对统计。引用用途和评价分别判定。</p>'
    authors = author_section(scholars, pairs, uses, images, checks, report)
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
    works, cases, network = work_sections(results, pairs, uses, membership, scholars, marks)
    slots = [a for p in pairs for a in p['citing']['authors']]
    matched = sum(bool(a.get('id')) for a in slots)
    coverage = [("纳入核查",n),("正文验收通过",report['body_accepted']),("正文未验收",counts['missing']),
                ("独立评价流程已判定",report['independent_evaluations']),("因预算或步数中止",report['budget_stops']),
                ("正文验收率",percent(report['body_accepted'],n,2)),("登记署名记录",len(slots)),("匹配到作者档案",matched),
                ("缺少作者编号",len(slots)-matched),("作者档案匹配率",percent(matched,len(slots),2)),
                ("学者外链访问检查通过",f'{report["links_available"]}/{report["links_checked"]}')]
    coverage_html = '<table class="audit-table"><tbody>' + ''.join(f'<tr><th scope="row">{h(k)}</th><td>{h(v)}</td></tr>' for k,v in coverage) + '</tbody></table>'
    coverage_html += funnel([('纳入配对',n),('取得全文',sum(bool(p['checks']['body']['versions']) for p in pairs)),('定位到正文引文',sum(bool(p['checks']['body']['located']) for p in pairs)),('正文验收通过',report['body_accepted'])])
    coverage_html += '<p class="note">覆盖率衡量本轮核查。分类准确率需独立标注评测。</p>'
    events_by_task = defaultdict(list)
    for event in events:
        events_by_task[event.get('task')].append(event)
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
        records.append(events_for(p, events_by_task))
        identity = p['approved'].get('identity')
        external = not identity or not excluded_author(identity['evidence'][0]['author'],results['identity'],config)
        records.append(pair_detail(p,results,table,marks[pid],external_identity=external)+'</details>')
    methods = (f'<p>数据源 {h(config["source"])}。代表作年份 {h(config["work_years"])}，施引年份 {h(config["citation_years"])}。'
               f'代表作按 {h(config["representative_rule"])} 排序，后续作品按 {h(config["candidate_rule"])} 排序。'
               f'已读取 {len(results["publication_rows"])} 条发表记录，扫描上限 {h(config["publication_scan"])} 条。'
               f'每篇代表作候选扫描上限 {h(config["candidate_scan"])}，核查上限 {h(config["candidates_per_work"])}。'
               f'</p><p>HTTP、工具、模型调用预算分别为 {h(config["network_budget"])}、{h(config["tool_budget"])}、{h(config["model_budget"])}。'
               f'正文最多 {h(config.get("body_max_steps",config["max_steps"]))} 步，身份最多 {h(config["max_steps"])} 步。</p>'
               f'<p>{h(results["identity"].get("rule"))}。'
               '正文结论以通过两级验收的实际证据为依据，身份核查限于指定人数、公开官方出处及独立署名关联材料。'
               '合著成果可能跨老师重复。明确肯定与转述分别展示。</p>')
    if focus := config.get('focus'):
        methods += f'<p>关注问题：{h(focus)}</p>'
    if not (config.get('official_search') or config.get('official_directories')):
        methods += '<p>本轮缺少配置的官方身份搜索来源，未核实的头衔保留为待核验。</p>'
    if selection := results.get('acceptance_sample'):
        methods += f'<p>独立正文验收样本：定向选入 {selection["directed"]} 篇。{local_link("sample-design.json","样本设计")}</p>'
    methods += audit_trace(events, pairs, USES_CN)
    methods += '<p>' + '　'.join(local_link(path, label) for path,label in [(companion(name,'summary'),'运行覆盖统计'),(companion(name,'coverage'),'逐代表作核查覆盖'),(companion(name,'link-check'),'学者链接核查结果'),(evidence_file,'结构化证据表'),('catalog.json','候选清单'),('events.json','决策记录'),('actions.json','原始调用索引'),('failures.json','失败记录')]) + '</p>'
    person = results['identity']['person']
    _, frequent = frequencies(results['publication_rows'])
    tags = config.get('work_keywords') or [TRANSLATIONS.get(t,t) for t,_ in frequent[:3]]
    homepage = results['identity'].get('homepage')
    credits = (link(homepage['url'],'学者主页') + local_link(homepage['snapshot'],'主页快照')) if homepage else ''
    if 'target' in images: credits += link(images['target'][1],images['target'][2])
    heading = cover(person['name'],person.get('affiliation') or '机构未提供',results['identity']['author_id'],'论文引用调研',images.get('target'),tags,credits)
    nav = '<nav class="report-nav" aria-label="报告导航">' + ''.join(f'<a href="#{anchor}">{label}</a>' for anchor,label in SECTIONS) + '</nav>'
    # Preserve the former topic anchors in the navigation for saved links.
    nav = nav.replace('</nav>', '<a href="#topics">学者研究方向</a><a href="#impact-topics">施引论文主题</a></nav>')
    content = [overview,distribution,usage,authors,evaluations,works,cases or '<p>暂无重点案例。</p>',network or '<p>暂无引用关系。</p>',coverage_html,''.join(records),methods]
    page = ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="citetrace-report-format" content="impact-v1">'
            f'<title>{h(person["name"])} · 学术影响力调查</title><style>{CSS}\n{LAYOUT_CSS}</style></head><body>{heading}{nav}<main>'
            + ''.join(section(anchor,part) for (anchor,_),part in zip(SECTIONS, content)) + f'</main><script>{LAYOUT_JS}</script></body></html>')
    atomic_write(state.root/name, page.encode('utf-8'))
