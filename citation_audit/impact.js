(() => {
  const el = id => document.getElementById(id);
  const selection = el('selection');
  if (selection) {
    const selectionRows = [...selection.querySelectorAll('.selection-row')];
    const selector = el('selection-filter');
    function displaySelection() {
      let visible = 0;
      for (const row of selectionRows) {
        row.hidden = (selector.value === 'bonus' && Number(row.dataset.bonus) === 0) ||
          (selector.value === 'changed' && row.dataset.changed !== '1');
        if (!row.hidden) visible++;
      }
      el('selection-count').textContent = `显示 ${visible} / ${selectionRows.length} 篇`;
    }
    selector.addEventListener('change', displaySelection);
    displaySelection();
  }
  const rows = [...document.querySelectorAll('.row14')];
  const fields = ['work14', 'use14', 'eval14', 'author14', 'query14'];
  function filter() {
    let count = 0;
    for (const row of rows) {
      const tags = row.dataset.tags.split(' ');
      row.hidden = !((!el('work14').value || row.dataset.work === el('work14').value) &&
        ['use14', 'eval14', 'author14'].every(id => el(id).value === 'all' || tags.includes(el(id).value)) &&
        row.textContent.toLowerCase().includes(el('query14').value.trim().toLowerCase()));
      if (!row.hidden) count++;
    }
    el('total14').textContent = `显示 ${count} / ${rows.length} 对`;
  }
  function reset() {
    for (const id of fields) el(id).value = ['use14', 'eval14', 'author14'].includes(id) ? 'all' : '';
    filter();
  }
  function reveal() {
    let target;
    try { target = el(decodeURIComponent(location.hash.slice(1))); } catch { return; }
    if (!target) return;
    const row = target.closest('.row14');
    if (row && row.hidden) reset();
    for (let node = target; node; node = node.parentElement) {
      if (node.tagName === 'DETAILS') node.open = true;
    }
    requestAnimationFrame(() => target.scrollIntoView({block: 'start'}));
  }
  for (const id of fields) el(id).addEventListener('input', filter);
  el('reset14').addEventListener('click', reset);
  document.querySelectorAll('[data-filter]').forEach(a => a.addEventListener('click', () => {
    reset(); el(a.dataset.filter).value = a.dataset.value; filter();
  }));
  document.addEventListener('click', event => { if (event.target.closest('a[href^="#"]')) requestAnimationFrame(reveal); });
  window.addEventListener('hashchange', reveal);
  filter(); reveal();
  const graph = el('citation-graph');
  if (graph) {
    const {records, people, uses} = JSON.parse(graph.dataset.content);
    const svg = graph.querySelector('.graph-edges');
    const frame = graph.querySelector('.graph-frame');
    const area = el('graph-nodes');
    const work = el('graph-work');
    const kind = el('graph-kind');
    const more = el('graph-more');
    let limit = 6;
    let edges = [];

    function column(label) {
      const container = document.createElement('div');
      container.className = 'graph-column';
      const heading = document.createElement('h3');
      heading.textContent = label;
      const stack = document.createElement('div');
      stack.className = 'graph-stack';
      container.append(heading, stack);
      area.append(container);
      return stack;
    }

    function card(title, label, href, className = '') {
      const link = document.createElement('a');
      link.href = href;
      link.className = 'graph-card ' + className;
      const heading = document.createElement('strong');
      heading.textContent = title;
      const subtitle = document.createElement('small');
      subtitle.textContent = label;
      link.append(heading, subtitle);
      return link;
    }

    function drawEdges() {
      const bounds = frame.getBoundingClientRect();
      svg.replaceChildren();
      if (!bounds.width || !bounds.height) return;
      svg.setAttribute('viewBox', `0 0 ${bounds.width} ${bounds.height}`);
      const palette = getComputedStyle(document.documentElement);
      for (const [from, to, token] of edges) {
        const a = from.getBoundingClientRect(), b = to.getBoundingClientRect();
        const x1 = a.right - bounds.left - frame.clientLeft, y1 = a.top + a.height / 2 - bounds.top - frame.clientTop;
        const x2 = b.left - bounds.left - frame.clientLeft, y2 = b.top + b.height / 2 - bounds.top - frame.clientTop;
        if (x2 <= x1) continue;
        const bend = (x1 + x2) / 2;
        const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
        path.setAttribute('d', `M ${x1} ${y1} C ${bend} ${y1}, ${bend} ${y2}, ${x2} ${y2}`);
        path.setAttribute('fill', 'none');
        path.setAttribute('stroke', palette.getPropertyValue(token).trim());
        path.setAttribute('stroke-opacity', '0.55');
        path.setAttribute('stroke-width', '1.5');
        svg.append(path);
      }
    }

    function renderGraph() {
      const relevant = records.filter(r => r.work === work.value &&
        (kind.value === 'all' || (kind.value === 'positive' ? r.positive :
          kind.value === 'scholar' ? r.people.length : r.use === kind.value)));
      const visible = relevant.slice(0, limit);
      area.replaceChildren();
      edges = [];
      more.hidden = visible.length >= relevant.length;
      el('graph-status').textContent = `显示 ${visible.length} / ${relevant.length} 对 · 点击节点查看记录`;
      if (!visible.length) {
        const empty = document.createElement('p');
        empty.className = 'graph-empty';
        empty.textContent = '当前筛选条件下暂无可展示的引用关系。';
        area.append(empty);
        drawEdges();
        return;
      }
      const workStack = column('代表作');
      const paperStack = column('施引论文');
      const scholarStack = column('已核实知名学者');
      const target = card(work.selectedOptions[0].textContent, '查看代表作影响力',
        '#work-' + (work.selectedIndex + 1), 'target');
      workStack.append(target);
      const authors = new Map();
      for (const record of visible) {
        const note = record.positive ? '明确正向评价 · ' + uses[record.use] : uses[record.use];
        const paper = card(record.title, note, '#full-' + record.id);
        paperStack.append(paper);
        edges.push([target, paper, record.positive ? '--accent' : '--cyan']);
        for (const key of record.people) {
          if (!authors.has(key)) {
            const person = people[key];
            const author = card(person.name, '查看身份核验依据', '#' + person.anchor, 'person');
            scholarStack.append(author);
            authors.set(key, author);
          }
          edges.push([paper, authors.get(key), '--violet']);
        }
      }
      if (!authors.size) {
        const empty = document.createElement('p');
        empty.className = 'note';
        empty.textContent = '当前展示的论文暂无已核实知名学者署名。';
        scholarStack.append(empty);
      }
      requestAnimationFrame(drawEdges);
    }

    for (const filter of [work, kind]) filter.addEventListener('change', () => { limit = 6; renderGraph(); });
    more.addEventListener('click', () => { limit += 6; renderGraph(); });
    if ('ResizeObserver' in window) new ResizeObserver(drawEdges).observe(frame);
    window.addEventListener('resize', drawEdges);
    renderGraph();
  }
})();
