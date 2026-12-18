(() => {
  const el = id => document.getElementById(id);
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
  document.querySelectorAll('a[href^="#"]').forEach(a => a.addEventListener('click', () => requestAnimationFrame(reveal)));
  window.addEventListener('hashchange', reveal);
  filter(); reveal();
})();
