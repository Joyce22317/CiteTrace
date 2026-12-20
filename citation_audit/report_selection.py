"""Visualize scored representative works and their traceable auxiliary evidence."""
from collections import Counter

from .report import h, link


DIMENSIONS = (("github", "GitHub", "已核实官方仓库"),
              ("huggingface", "Hugging Face", "已核实模型与数据集"),
              ("award", "论文荣誉", "已核实论文级荣誉"))
STATES = {"full": "满档", "half": "半档", "below": "已核实未达门槛", "unknown": "未核实"}


def scored_works(results):
    return [(index, group['representative']) for index, group in enumerate(results['groups'], 1)
            if group['representative'].get('representative_impact')]


def dimension_state(dimension, entries):
    if not entries:
        return 'unknown'
    if dimension.get('tier') == 1:
        return 'full'
    if dimension.get('tier') == 0.5:
        return 'half'
    return 'below'


def verified_entries(key, dimension):
    if key == 'award':
        return [entry for entry in dimension.get('evidence', [])
                if entry.get('verified') is True and entry.get('url') and entry.get('name')]
    return [entry for entry in dimension.get('evidence', [])
            if type(entry.get('value')) is int and entry.get('url')]


def score_text(value):
    return f'{value:,.2f}'


def evidence_date(value):
    value = str(value or '')
    return value.split(' historical ', 1)[0].split('T', 1)[0]


def overview(results):
    works = scored_works(results)
    if not works:
        return ''
    cards = []
    total = len(results['groups'])
    for key, label, description in DIMENSIONS:
        resources = set()
        states = Counter()
        for _, work in works:
            dimension = work['representative_impact']['dimensions'].get(key, {})
            entries = verified_entries(key, dimension)
            states[dimension_state(dimension, entries)] += 1
            for item in entries:
                if key == 'award':
                    resources.add((work['id'], item['url'], item.get('name')))
                else:
                    resources.add(item['url'].rstrip('/').casefold())
        states['unknown'] += total - len(works)
        qualified = states['full'] + states['half']
        segments = ''.join(f'<span class="{state}" style="flex:{states[state]}" title="{STATES[state]} {states[state]} 篇"></span>'
                           for state in STATES if states[state])
        cards.append(f'<div class="selection-observation signal-{key}"><div class="observation-top">'
                     f'<span class="signal-mark" aria-hidden="true"></span><span>{h(label)}</span></div>'
                     f'<div class="observation-number"><strong>{len(resources)}</strong><span>{h(description)}</span></div>'
                     f'<div class="observation-track" aria-label="{qualified}/{total} 篇代表作获得加分">{segments}</div>'
                     f'<div class="observation-caption"><span>{qualified} 篇获得加分</span>'
                     f'<span>{states["unknown"]} 篇未核实</span></div></div>')
    credited = sum(w['representative_impact']['bonus_percent'] > 0 for _, w in works)
    return ('<div class="selection-overview"><div class="selection-subhead"><h3>选文辅助影响力</h3>'
            f'<span class="selection-coverage">{credited} / {total} 篇代表作获得辅助加分</span></div>'
            f'<div class="selection-observation-grid">{"".join(cards)}</div>'
            '<div class="selection-status-legend"><span><i class="full"></i> 满档</span>'
            '<span><i class="half"></i> 半档</span><span><i class="below"></i> 未达门槛</span>'
            '<span><i class="unknown"></i> 未核实</span></div>'
            '<p class="note">资源按唯一链接计数，论文荣誉按论文与奖项计数。未核实的辅助证据按零加分处理。 '
            '<a href="#selection">查看综合评分与入选依据 ↗</a></p></div>')


def selection_summary(results, works):
    selection = results.get('representative_selection', {})
    candidates = selection.get('candidates') or [row['work'] for row in results.get('publication_rows', [])
                                                   if row['work'].get('representative_impact')]
    if not candidates:
        return ''
    scanned = selection.get('scanned', len(results.get('publication_rows', [])))
    eligible = len(candidates)
    queried = sum(any(d.get('status') != '低于理论入选线' for d in w['representative_impact']['dimensions'].values())
                  for w in candidates)
    selected = len(works)
    labels = ((scanned, '发表候选记录'), (eligible, '资格及版本核查后'),
              (queried, '进入辅助核查范围'), (selected, '最终代表作'))
    items = ''.join(f'<div><strong>{count}</strong><span>{label}</span></div>' for count, label in labels)
    initial = sorted(candidates, key=lambda w: w['representative_impact']['initial_rank'])[:selected]
    threshold = min(w['representative_impact']['citation_count'] + 1 for w in initial)
    record = works[0][1]['representative_impact']
    dates = f'被引量快照 {h(evidence_date(record.get("citation_query_time")))} · 辅助证据查询 {h(evidence_date(record.get("query_time")))}'
    settings = record.get('settings', {})
    cap = sum(settings.get('weights_bp', {}).values()) / 100
    note = selection.get('scope_note', '')
    return (f'<details class="selection-scope"><summary>查看候选范围与入选依据</summary>'
            f'<div class="selection-stage-grid">{items}</div>'
            f'<p class="note">依据总加分上限 {cap:g}% 与被引基础入选线 {threshold:g} 分，缩小辅助证据核查范围。'
            f' {h(note)}</p><p class="note">{dates} · <a href="catalog.json">候选及评分记录 ↗</a></p></details>')


def ranking(results):
    works = scored_works(results)
    if not works:
        return ''
    works.sort(key=lambda item: item[1]['representative_impact']['final_rank'])
    largest = max(w['representative_impact']['score'] for _, w in works) or 1
    rows = []
    for index, work in works:
        record = work['representative_impact']
        citation = record['citation_count']
        base = citation + 1
        weights = record['settings']['weights_bp']
        components = [('base', '被引基础分', base)] + [(key, label, base * weights[key] / 10_000 * record['dimensions'][key]['tier'])
                                                        for key, label, _ in DIMENSIONS]
        segments = ''.join(f'<i class="score-{key}" style="width:{100 * value / largest:.4f}%"'
                           f' title="{h(label)} {score_text(value)}"></i>' for key, label, value in components if value)
        description = '，'.join(f'{label} {score_text(value)}' for _, label, value in components if value)
        delta = record['initial_rank'] - record['final_rank']
        delta_style = 'up' if delta > 0 else 'down' if delta < 0 else 'same'
        delta_label = f'↑ {delta}' if delta > 0 else f'↓ {-delta}' if delta < 0 else '—'
        bonus = record['bonus_percent']
        cap = sum(weights.values()) or 1
        bonus_segments = ''.join(f'<i class="score-{key}" style="width:{100 * weights[key] * record["dimensions"][key]["tier"] / cap:.4f}%"></i>'
                                 for key, _, _ in DIMENSIONS if record['dimensions'][key]['tier'])
        mini = f'<div class="selection-bonus-track" aria-hidden="true">{bonus_segments}</div>' if bonus else ''
        rows.append(f'<tr class="selection-row" data-final="{record["final_rank"]}"'
                    f' data-bonus="{bonus:g}" data-changed="{int(bool(delta))}">'
                    f'<td class="selection-rank">{record["final_rank"]}</td><td class="selection-title">'
                    f'<a href="#work-{index}">{h(work["title"])}</a></td>'
                    f'<td class="selection-num">{citation:,}</td><td class="selection-chart-cell">'
                    f'<div class="selection-score-track" role="img" aria-label="{h(description)}">{segments}</div></td>'
                    f'<td class="selection-num selection-score">{score_text(record["score"])}</td>'
                    f'<td class="selection-num {"has-bonus" if bonus else ""}">{bonus:g}%{mini}</td>'
                    f'<td class="selection-num selection-delta {delta_style}">{delta_label}</td></tr>')
    credited = sum(w['representative_impact']['bonus_percent'] > 0 for _, w in works)
    changed = sum(w['representative_impact']['initial_rank'] != w['representative_impact']['final_rank'] for _, w in works)
    first = works[0][1]['representative_impact']
    cap = sum(first['settings']['weights_bp'].values()) / 100
    query = evidence_date(first.get('query_time'))
    citation_date = evidence_date(first.get('citation_query_time'))
    legend = ''.join(f'<span><i class="score-{key}"></i>{h(label)}（最高 {first["settings"]["weights_bp"][key] / 100:g}%）</span>'
                     for key, label, _ in DIMENSIONS)
    return (f'<div class="selection-summary"><div><strong>{len(works)}</strong><span>篇代表作</span></div>'
            f'<div><strong>{credited}</strong><span>篇获得辅助加分</span></div>'
            f'<div><strong>{changed}</strong><span>篇名次变化</span></div>'
            f'<div><strong>{cap:g}%</strong><span>辅助加分上限</span></div></div>'
            '<div class="selection-controls">'
            '<label class="selection-filter-label">筛选<select id="selection-filter">'
            '<option value="all">全部代表作</option><option value="bonus">有辅助加分</option>'
            '<option value="changed">有名次变化</option></select></label></div>'
            '<div class="selection-legend"><span><i class="score-base"></i> 被引基础分</span>'
            f'{legend}</div>'
            '<div class="selection-table-scroll"><table class="selection-table"><thead><tr>'
            '<th scope="col">名次</th><th scope="col">代表作</th><th scope="col">被引量</th>'
            '<th scope="col">分数构成</th><th scope="col">综合分</th><th scope="col">加分</th>'
            '<th scope="col">变化</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>'
            f'<p class="note selection-foot"><span id="selection-count" aria-live="polite">显示 {len(works)} / {len(works)} 篇</span>'
            f'<span>被引量快照 {h(citation_date)} · 辅助证据 {h(query)} · 点击论文查看证据详情</span></p>'
            + selection_summary(results, works))


def work_details(work):
    record = work.get('representative_impact')
    if not record:
        return ''
    chips, rows, awards = [], [], []
    weights = record['settings']['weights_bp']
    for key, label, _ in DIMENSIONS:
        dimension = record['dimensions'][key]
        entries = verified_entries(key, dimension)
        tier = dimension['tier']
        state = dimension_state(dimension, entries)
        status = STATES[state]
        if key == 'award' and entries:
            links = ''.join(f'<li>{link(entry["url"], entry["name"])}</li>' for entry in entries)
            awards.append(f'<div class="selection-award-card signal-award"><div class="selection-award-heading">'
                          f'<span>{h(label)}</span><strong>+{weights[key] * tier / 100:g}%</strong></div>'
                          f'<ul>{links}</ul></div>')
            continue
        items = []
        for entry in entries:
            sources = []
            text = f'{entry["value"]:,} Stars' if key == 'github' else f'{entry["value"]:,} 次下载 / 30 天'
            sources.append(link(entry['url'], text))
            if entry.get('association_url'):
                sources.append(link(entry['association_url'], '论文归属'))
            if entry.get('downstream'):
                sources.append(link(entry['downstream']['url'], '独立复用'))
            items.append(' · '.join(sources))
        metric = max((entry['value'] for entry in entries), default=None)
        brief = (f'{metric:,} Stars' if key == 'github' else f'{metric:,} 下载') if metric is not None else status
        chips.append(f'<div class="selection-chip signal-{key} {state}"><span>{h(label)}</span><strong>{h(brief)}</strong></div>')
        rows.append(f'<li><span class="selection-evidence-label signal-{key}"><i></i>{h(label)}</span>'
                    f'<span>{h(status)} · +{weights[key] * tier / 100:g}%</span>'
                    f'<div>{"<br>".join(items) if items else "暂无可核实证据"}</div></li>')
    chips_html = f'<div class="selection-chip-grid">{"".join(chips)}</div>' if chips else ''
    awards_html = ''.join(awards)
    details = ('<details class="selection-evidence"><summary>开源资源与论文荣誉证据</summary>'
               f'<ul class="selection-evidence-list">{"".join(rows)}</ul>'
               f'<p class="note">核查日期 {h(evidence_date(record.get("query_time")))}</p></details>') if rows else ''
    final = record['final_rank']
    return ('<div class="work-selection"><div class="work-selection-stats">'
            f'<div><span>综合排名</span><strong>#{final}</strong></div>'
            f'<div><span>综合分</span><strong>{score_text(record["score"])}</strong><small>被引 {record["citation_count"]:,} 次</small></div>'
            f'<div><span>辅助加分</span><strong>{record["bonus_percent"]:g}%</strong></div></div>'
            f'{chips_html}{awards_html}{details}</div>')
