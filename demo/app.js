'use strict';

const $ = id => document.getElementById(id);
const form = $('audit-form');
const fields = form.elements;
const numbers = [...form.querySelectorAll('input[type="number"]')];
const year = new Date().getFullYear();
fields.work_to.value = fields.cite_to.value = year;
const defaults = Object.fromEntries(numbers.map(input => [input.name, input.value]));
const englishName = /^(?=.*\p{Script=Latin})[\p{Script=Latin}\p{Mark} .,'’‐‑-]+$/u;
const locked = ['representatives', 'candidates_per_work', 'publication_scan', 'candidate_scan'];
const editablePlan = ['network_budget', 'tool_budget', 'model_budget', 'verifier_reserve', 'max_steps'];
const uses = {method_adoption: '方法采用', resource_reuse: '资源复用', extension: '研究扩展',
  comparison: '实验比较', background: '背景提及', unclear: '用途待核', missing: '未通过正文验收'};
const quoteKinds = {direct: '直接肯定', joint: '共同肯定', comparison: '正向实验比较'};
const formatNumber = new Intl.NumberFormat('zh-CN');
const presetData = new Map();
const presetButtons = [...form.querySelectorAll('[data-preset]')];
const sampleCache = new Map();
let activePreset = '';
let options = null;
let activePreview;
let activeCase;
let graphLimit = 5;
let reportVersion = 0;
let activeRun;
let submitted = false;
let authorSearch;
let selectedAuthor;

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined && text !== null) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function link(url, label, className, external = false) {
  if (!url) return null;
  let destination;
  try { destination = new URL(url, location.origin); } catch { return null; }
  if (!['https:', 'http:'].includes(destination.protocol)) return null;
  const anchor = node('a', label, className);
  anchor.href = destination.href;
  if (external || destination.origin !== location.origin) {
    anchor.target = '_blank';
    anchor.rel = 'noopener noreferrer';
  }
  return anchor;
}

function links(items) {
  const row = node('div', null, 'record-links');
  row.append(...items.filter(Boolean));
  return row;
}

async function request(path, init) {
  const response = await fetch(path, init);
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(data?.error || `请求未完成（HTTP ${response.status}）。`);
    error.status = response.status;
    throw error;
  }
  if (!data) throw new Error('服务未返回可读数据。');
  return data;
}

function message(text = '', info = false) {
  $('form-message').textContent = text;
  $('form-message').classList.toggle('info', info);
  $('form-message').hidden = !text;
}

function expandedRun() {
  return Boolean(activePreset) || Object.entries(options?.standard_limits || {})
    .some(([field, limit]) => fields[field].valueAsNumber > limit);
}

function settingsChanged() {
  const catalog = fields.mode.value === 'catalog';
  const isOpenAlex = fields.source.value === 'openalex';
  $('semantic-id').hidden = isOpenAlex;
  $('openalex-id').hidden = !isOpenAlex;
  $('search-authors').hidden = !isOpenAlex || Boolean(activePreset);
  const expanded = expandedRun();
  $('demo-code').hidden = catalog || !expanded || !options?.access_code;
  form.querySelector('button[type="submit"] span').textContent = catalog ? '检索候选论文' : '开始调查';
  const pairs = fields.representatives.valueAsNumber * fields.candidates_per_work.valueAsNumber;
  const scope = Number.isInteger(pairs) && pairs > 0 ? `最多 ${formatNumber.format(pairs)} 对引用。` : '';
  const modeNote = catalog ? '仅检索候选论文。' : expanded
    ? '扩样完整调查需要 Demo 访问码。可保留此页或刷新查看进度。' : '完成后自动展示报告预览。';
  $('run-note').textContent = scope + modeNote;
}

form.addEventListener('change', settingsChanged);
for (const input of numbers) input.addEventListener('input', settingsChanged);
form.addEventListener('invalid', event => {
  const panel = event.target.closest('details');
  if (panel) panel.open = true;
}, true);

async function initializeForm() {
  const [service, presets] = await Promise.allSettled([request('/demo/api/options'), request('/api/presets')]);
  if (service.status === 'fulfilled') {
    options = service.value;
    const model = options.hosted ? '交大模型已配置' : '交大模型待管理员配置';
    const openalex = options.openalex ? 'OpenAlex 已配置' : 'OpenAlex 待管理员配置';
    $('service-note').textContent = `${model} · ${openalex}`;
  }
  if (presets.status === 'fulfilled') {
    for (const item of presets.value.items) {
      presetData.set(item.key, item);
    }
    for (const button of presetButtons) button.disabled = Boolean(button.dataset.preset && !presetData.has(button.dataset.preset));
  }
  settingsChanged();
}

function applyPreset(key) {
  const preset = presetData.get(key);
  if (key && !preset) return;
  clearAuthorSearch();
  activePreset = key;
  for (const button of presetButtons) button.setAttribute('aria-pressed', String(button.dataset.preset === key));
  if (preset) {
    fields.name.value = preset.aliases[0];
    fields.affiliation.value = preset.affiliation;
    fields.homepage.value = preset.homepage || '';
    fields.orcid.value = '';
    fields.source.value = 'openalex';
    fields.author_id.value = preset.openalex_id;
    fields.work_keywords.value = Array.isArray(preset.work_keywords) ? preset.work_keywords.join('，') : preset.work_keywords || '';
    fields.focus.value = preset.focus || '';
    $('preset-note').textContent = `${preset.plan.representatives} 篇代表作，每篇最多 ${preset.plan.candidates_per_work} 篇施引论文。`;
  }
  $('preset-note').hidden = !preset;
  for (const field of [...locked, ...editablePlan]) fields[field].value = preset?.plan?.[field] ?? defaults[field];
  for (const field of [...locked, 'source', 'name', 'author_id']) fields[field].disabled = Boolean(preset);
  settingsChanged();
}
for (const button of presetButtons) button.addEventListener('click', () => applyPreset(button.dataset.preset));

function query(path, params) { return `${path}?${new URLSearchParams(params)}`; }

function updateAuthorSelection(author) {
  selectedAuthor = author;
  const status = $('selected-author');
  status.hidden = !author;
  status.textContent = author ? `已选择 ${author.name}（${author.id}）` : '';
  for (const button of $('author-results').querySelectorAll('[data-author-id]')) {
    const selected = author?.id === button.dataset.authorId;
    button.setAttribute('aria-pressed', String(selected));
    button.textContent = selected ? '已选为调查对象' : '选为调查对象';
  }
}

function clearAuthorSearch() {
  authorSearch?.abort();
  $('search-authors').disabled = false;
  $('author-panel').hidden = true;
  $('author-results').replaceChildren();
  if (selectedAuthor && fields.author_id.value === selectedAuthor.id) fields.author_id.value = '';
  updateAuthorSelection();
}

fields.name.addEventListener('input', clearAuthorSearch);
fields.affiliation.addEventListener('input', clearAuthorSearch);
fields.source.addEventListener('change', clearAuthorSearch);
fields.author_id.addEventListener('input', () => updateAuthorSelection());

function authorPapers(author, institution, signal) {
  const details = node('details', null, 'author-papers');
  const status = node('p', '', 'muted');
  status.setAttribute('role', 'status');
  details.append(node('summary', '查看论文署名样例'), status);

  let loading = false;
  let loaded = false;
  details.addEventListener('toggle', async () => {
    if (!details.open || loading || loaded) return;
    loading = true;
    status.textContent = '正在读取论文…';
    try {
      const result = await request(query('/api/examples', {id: author.id, institution: institution.id}), {signal});
      if (!result.items) throw new Error();
      loaded = true;
      if (!result.items.length) {
        status.textContent = '索引未返回可核对的样例论文，可打开作者记录查看更多。';
        return;
      }
      const papers = node('ul');
      for (const work of result.items) {
        const item = node('li');
        item.append(link(`https://openalex.org/${work.id}`, `${work.title}${work.year ? `（${work.year}）` : ''}`));
        papers.append(item);
      }
      status.replaceWith(papers);
    } catch {
      if (!signal.aborted) status.textContent = '暂时无法读取论文。收起后再展开可重试。';
    } finally {
      loading = false;
    }
  });
  return details;
}

function authorCard(author, institution, signal) {
  const card = node('article', null, 'author-card');
  const profile = author.checked_profile;
  if (profile) card.classList.add('has-checked-profile');
  const title = node('h3', profile ? `${profile.name} · ${author.name}` : author.name);
  const facts = node('dl');
  const rows = [
    [profile ? '机构' : '机构（索引记录）', profile?.institution || author.recent.join(' · ') || '待核对'],
    ['院系', profile?.department || '待核对'],
    ['研究方向', profile?.research || author.topics.join(' · ') || '待核对'],
  ];
  for (const [label, value] of rows) {
    facts.append(node('dt', label), node('dd', value));
  }
  card.append(title, facts);
  if (profile) {
    const evidence = node('div', null, 'author-evidence');
    evidence.append(node('p', profile.evidence), links([
      link(profile.faculty_url, '学院教师主页'), link(profile.publications_url, '个人发表目录'),
    ]));
    card.append(evidence);
  }
  if (author.shared_orcid) {
    card.append(node('p', '本组候选有多条记录共享同一 ORCID。请用研究主题和署名论文核对。', 'author-conflict'));
  }
  card.append(links([
    link(`https://openalex.org/${author.id}`, `OpenAlex ${author.id}`),
    link(author.orcid, `ORCID ${author.orcid?.split('/').filter(Boolean).at(-1) || ''}`),
  ]), authorPapers(author, institution, signal));

  const confirm = node('button', '选为调查对象', 'button quiet');
  confirm.type = 'button';
  confirm.dataset.authorId = author.id;
  confirm.addEventListener('click', () => {
    fields.author_id.value = author.id;
    updateAuthorSelection(author);
    $('search-authors').focus();
  });
  card.append(confirm);
  return card;
}

async function showAuthors(name, institution, signal) {
  const area = $('author-results');
  const status = $('author-status');
  status.textContent = `正在查找 ${institution.name} 的作者记录…`;
  area.replaceChildren();
  const {items} = await request(query('/api/authors', {name, institution: institution.id}), {signal});
  if (signal.aborted) return;
  status.textContent = items.length
    ? `${institution.name} · ${items.length} 条记录。请对照机构、院系和研究方向后选择。索引机构可能是过往单位。`
    : '未找到匹配的作者。可核对英文论文署名或填写 OpenAlex 作者 ID。';
  area.replaceChildren(...items.map(author => authorCard(author, institution, signal)));
  updateAuthorSelection(selectedAuthor);
}

$('search-authors').addEventListener('click', async () => {
  const button = $('search-authors');
  const name = fields.name.value.trim();
  const affiliation = fields.affiliation.value.trim();
  if (!englishName.test(name) || !affiliation) return message('请先填写英文论文署名和所属机构。');
  if (options && !options.openalex) return message('服务端尚未配置 OpenAlex。请联系部署管理员。');
  authorSearch?.abort();
  authorSearch = new AbortController();
  const {signal} = authorSearch;
  button.disabled = true;
  message();
  const area = $('author-results');
  const status = $('author-status');
  $('author-panel').hidden = false;
  $('author-results-title').focus();
  status.textContent = '正在查找机构与作者…';
  area.replaceChildren();
  try {
    const {items} = await request(query('/api/institutions', {name: affiliation}), {signal});
    if (signal.aborted) return;
    const exact = items.filter(entry => entry.exact);
    if (items.length === 1 || exact.length === 1) {
      await showAuthors(name, exact[0] || items[0], signal);
    } else {
      const institutionButtons = (exact.length ? exact : items).map(entry => {
        const pick = node('button', [entry.name, entry.location].filter(Boolean).join(' · '), 'button quiet');
        pick.type = 'button';
        pick.addEventListener('click', async () => {
          $('author-results-title').focus({preventScroll: true});
          try { await showAuthors(name, entry, signal); } catch (error) {
            if (!signal.aborted) status.textContent = error.message;
          }
        });
        return pick;
      });
      status.textContent = items.length ? '请选择索引中的机构。' : '未匹配到机构，可尝试学校英文全称。';
      area.replaceChildren(...institutionButtons);
    }
  } catch (error) {
    if (!signal.aborted) status.textContent = error.message;
  } finally {
    if (!signal.aborted) button.disabled = false;
  }
});

function makePayload() {
  const preset = presetData.get(activePreset);
  const data = Object.fromEntries(new FormData(form));
  delete data.mode;
  for (const input of numbers) data[input.name] = input.valueAsNumber;
  for (const field of ['name', 'affiliation', 'homepage', 'orcid', 'author_id', 's2_id', 'source']) {
    data[field] = fields[field].value.trim();
  }
  data.catalog_only = fields.mode.value === 'catalog';
  if (preset) data.campus_sample = 'on';
  if (data.source === 'openalex') data.author_id = data.author_id.replace(/^https:\/\/openalex\.org\/(?:authors\/)?/i, '');
  if (!englishName.test(data.name)) {
    fields.name.focus();
    throw new Error('学者姓名须使用英文论文署名，例如 Lu Chen。');
  }
  if (![data.affiliation, data.homepage, data.orcid].some(Boolean)) {
    fields.affiliation.focus();
    throw new Error('请至少填写所属机构、个人或学术主页、ORCID 中的一项。');
  }
  if (numbers.some(input => !Number.isInteger(data[input.name]))) throw new Error('年份、数量和预算必须为整数。');
  if (data.work_from > data.work_to || data.cite_from > data.cite_to) throw new Error('起始年份不能晚于结束年份。');
  if (data.publication_scan < data.representatives || data.candidate_scan < data.candidates_per_work) throw new Error('扫描上限应大于或等于对应纳入数。');
  if (data.verifier_reserve >= data.model_budget) throw new Error('验收预留必须小于模型预算。');
  if (options && data.source === 'openalex' && !options.openalex) {
    throw new Error('服务端尚未配置 OpenAlex。请联系部署管理员。');
  }
  if (!data.catalog_only && options && !options.hosted) {
    throw new Error('服务端尚未配置交大模型。请联系部署管理员。');
  }
  if (!data.catalog_only && expandedRun() && options) {
    if (!options.access_code) throw new Error('扩样完整调查尚未开放。可选仅检索，或请管理员配置 Demo 访问码。');
    data.demo_code = data.demo_code?.trim();
    if (!data.demo_code) {
      fields.demo_code.focus();
      throw new Error('请输入扩样调查的 Demo 访问码。');
    }
  }
  return data;
}

function showRun(title, detail, counts, retry) {
  const panel = $('run-state');
  panel.hidden = false;
  const head = node('div');
  head.append(node('h3', title));
  if (retry) {
    const button = node('button', '重新检查', 'button quiet small');
    button.type = 'button'; button.addEventListener('click', retry); head.append(button);
  }
  panel.replaceChildren(head, node('p', detail, 'hint'));
  if (counts?.tasks) {
    const progress = node('progress');
    progress.max = counts.tasks; progress.value = counts.finished;
    progress.setAttribute('aria-label', '已完成核查任务');
    panel.append(progress, node('p', `${counts.finished} / ${counts.tasks} 个任务 · 已定位 ${counts.located || 0} 对 · 正文通过 ${counts.approved || 0} 对`, 'hint'));
  }
}

async function pollRun(id, version, failures = 0) {
  if (activeRun !== id) return;
  try {
    const status = await request(`/api/audits/${id}`, {signal: AbortSignal.timeout(20000)});
    if (activeRun !== id) return;
    if (status.status === 'running') {
      showRun(status.phase || '正在调查', status.name || '正在准备文献目录。', status.counts);
      setTimeout(() => pollRun(id, version), 5000);
      return;
    }
    if (status.status === 'failed') {
      showRun('调查未完成', status.message || '请检查身份线索与服务凭据。');
      activeRun = undefined;
      return;
    }
    if (status.catalog_only) {
      const catalog = await request(`/audits/${id}/catalog.json`);
      showRun('候选检索完成', '已取得作者、代表作和候选论文目录。');
      if (version === reportVersion) renderCatalog(catalog, id);
    } else {
      try {
        const preview = await request(`/audits/${id}/preview.json`);
        const stopped = preview.summary.budget_stops || 0;
        const detail = stopped ? `报告已生成。有 ${stopped} 对引用的核查受预算或步数限制。` : '本次实时报告已生成。';
        if (version === reportVersion) {
          renderPreview(preview);
          showRun('调查完成', detail);
        } else {
          showRun('调查完成', detail);
          const button = node('button', '查看实时报告', 'button quiet small');
          button.addEventListener('click', () => { reportVersion++; renderPreview(preview); });
          $('run-state').querySelector('div').append(button);
        }
      } catch (error) {
        showRun('调查完成', error.message);
        $('run-state').append(links([link(`/audits/${id}/report.html?download=1`, '下载 HTML 报告 ↗'),
          link(`/audits/${id}/report.zip`, '下载证据包 ↗')]));
      }
    }
    activeRun = undefined;
  } catch (error) {
    if (error.status !== 404 && failures < 2) {
      showRun('等待响应', '暂时无法读取任务，正在重试。');
      setTimeout(() => pollRun(id, version, failures + 1), 6000 * (failures + 1));
    } else {
      showRun('无法读取任务', error.status === 404 ? '结果已过期，或服务实例已经重启。' : error.message,
        null, error.status === 404 ? undefined : () => pollRun(id, version));
      if (error.status === 404) activeRun = undefined;
    }
  }
}

form.addEventListener('submit', async event => {
  event.preventDefault();
  if (submitted) return;
  if (activeRun) return message('当前调查仍在运行，请等待完成。');
  let data;
  try { data = makePayload(); } catch (error) { return message(error.message); }
  submitted = true;
  const submit = form.querySelector('button[type="submit"]');
  submit.disabled = true;
  const version = ++reportVersion;
  message('正在提交任务…', true);
  try {
    const {id} = await request('/demo/api/audits', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)});
    for (const name of ['demo_code', 'tavily_key']) fields[name].value = '';
    activeRun = id;
    history.replaceState(null, '', `#audit=${id}`);
    message();
    showRun('任务已接收', '正在准备候选论文。');
    $('run-state').scrollIntoView({block: 'start'});
    pollRun(id, version);
  } catch (error) { message(error.message); }
  finally { submitted = false; submit.disabled = false; }
});

function reportLink(preview, download = false) {
  return link(preview.report + (download ? '?download=1' : ''), download ? '下载 HTML ↘' : '完整报告 ↗',
    `button ${download ? 'primary' : 'quiet'}`, !download);
}

function metric(number, label, detail) {
  const card = node('div', null, 'metric');
  card.append(node('span', label), node('strong', formatNumber.format(number)), node('span', detail));
  return card;
}

function panels(show) {
  for (const id of ['graph-panel', 'scholar-panel', 'quote-panel']) $(id).hidden = !show;
}

function markMode(text) {
  $('result-mode').replaceChildren(node('span', null, 'signal'), document.createTextNode(text));
}

function previewPortrait(source, name) {
  const image = node('img', null, 'preview-portrait');
  image.src = source;
  image.alt = `${name}的头像`;
  return image;
}

function renderPreview(data) {
  activePreview = data;
  activeCase = undefined;
  graphLimit = 5;
  $('catalog').hidden = true;
  panels(true);
  if (data.mode === 'live') document.querySelectorAll('[data-sample]').forEach(button => button.setAttribute('aria-pressed', 'false'));
  const s = data.summary;
  markMode(data.mode === 'sample' ? '历史全量报告' : '实时调查 · 已回查');
  $('result-title').textContent = `${s.teacher} · 学术影响力总览`;
  if (data.portrait) $('result-title').prepend(previewPortrait(data.portrait, s.teacher));
  $('result-meta').textContent = [data.affiliation, `${s.representatives} 篇代表作`, `${s.distinct_citing_papers} 篇施引论文`, data.label].filter(Boolean).join(' · ');
  $('report-links').replaceChildren(reportLink(data), reportLink(data, true));
  $('metrics').replaceChildren(metric(s.pairs, '纳入核查', '按代表作—施引论文配对'),
    metric(s.body_accepted, '正文验收通过', `共 ${s.pairs} 对 · ${s.pairs ? (100 * s.body_accepted / s.pairs).toFixed(1) : '0'}%`),
    metric(s.substantial, '采用、复用或扩展', `${s.by_use.comparison || 0} 对另属实验比较`),
    metric(s.strict_positive, '正向评价', '直接肯定、共同肯定、正向比较'));
  const workFilter = $('work-filter');
  const preferred = data.cases[0]?.target;
  workFilter.replaceChildren(...data.works.map(w => new Option(w.title, w.id)));
  if (preferred) workFilter.value = preferred;
  $('relation-filter').value = 'all';
  renderGraph();
  renderScholars();
  renderQuotes();
}

async function loadSample(key, jump = true) {
  const version = ++reportVersion;
  document.querySelectorAll('[data-sample]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.sample === key)));
  try {
    if (!sampleCache.has(key)) sampleCache.set(key, await request(`/demo/samples/${key}/preview.json`));
    if (version !== reportVersion) return;
    renderPreview(sampleCache.get(key));
    if (jump) $('results').scrollIntoView({block: 'start'});
  } catch (error) {
    if (version !== reportVersion) return;
    $('result-title').textContent = '样例摘要暂不可用';
    $('result-meta').textContent = error.message;
    $('metrics').replaceChildren();
    $('report-links').replaceChildren(...[link(`/demo/samples/${key}/report.html?download=1`, '下载归档 HTML ↘', 'button primary')].filter(Boolean));
    panels(false);
  }
}
document.querySelectorAll('[data-sample]').forEach(button => button.addEventListener('click', () => loadSample(button.dataset.sample)));

function renderCatalog(data, id) {
  document.querySelectorAll('[data-sample]').forEach(button => button.setAttribute('aria-pressed', 'false'));
  panels(false);
  markMode('仅检索 · 已完成');
  const person = data.identity?.person || {};
  $('result-title').textContent = `${person.name || '学者'} · 候选目录`;
  $('result-meta').textContent = person.affiliation || '文献索引与身份消歧';
  $('metrics').replaceChildren(metric((data.groups || []).length, '选入代表作', '按当前筛选条件'),
    metric((data.pairs || []).length, '纳入直接引文', '候选论文配对'));
  $('report-links').replaceChildren(...[link(`/audits/${id}/catalog.json`, '下载目录 ↘', 'button primary')].filter(Boolean));
  $('catalog').hidden = false;
  const rows = (data.groups || []).map(group => {
    const row = node('details', null, 'record');
    const list = node('ul');
    for (const item of group.candidates || []) {
      const paper = item.work || {};
      if (!paper.title) continue;
      const li = node('li');
      li.append(link(paper.source_url, paper.title) || node('span', paper.title), node('span', ` · ${item.status || ''}`, 'hint'));
      list.append(li);
    }
    row.append(node('summary', group.representative.title), list);
    return row;
  });
  $('catalog-items').replaceChildren(...(rows.length ? rows : [node('p', '当前筛选范围内没有代表作。', 'hint')]));
}

function graphColumn(title) {
  const column = node('div', null, 'graph-column');
  const stack = node('div', null, 'graph-stack');
  column.append(node('p', title, 'graph-heading'), stack);
  return [column, stack];
}

function graphNode(title, detail, style = '', interactive = false) {
  const block = node(interactive ? 'button' : 'div', null, `graph-node ${style}`);
  if (interactive) { block.type = 'button'; block.setAttribute('aria-pressed', 'false'); }
  block.title = title;
  block.append(node('strong', title), node('span', detail));
  return block;
}

let graphEdges = [];
function drawEdges() {
  const canvas = $('edges');
  const frame = $('graph').getBoundingClientRect();
  if (!frame.width || !frame.height || !canvas.offsetWidth) return;
  const ratio = Math.min(devicePixelRatio || 1, 2);
  canvas.width = Math.round(frame.width * ratio);
  canvas.height = Math.round(frame.height * ratio);
  const ctx = canvas.getContext('2d');
  const palette = getComputedStyle(document.documentElement);
  ctx.scale(ratio, ratio);
  for (const edge of graphEdges) {
    const from = edge.from.getBoundingClientRect(), to = edge.to.getBoundingClientRect();
    const a = {x: from.right - frame.left, y: from.top + from.height / 2 - frame.top};
    const b = {x: to.left - frame.left, y: to.top + to.height / 2 - frame.top};
    if (b.x <= a.x) continue;
    const mid = (a.x + b.x) / 2;
    ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.bezierCurveTo(mid, a.y, mid, b.y, b.x - 2, b.y);
    ctx.strokeStyle = palette.getPropertyValue(edge.color).trim(); ctx.globalAlpha = edge.key === activeCase ? 1 : .57;
    ctx.lineWidth = edge.key === activeCase ? 2 : 1.1;
    ctx.stroke();
    ctx.beginPath(); ctx.moveTo(b.x - 5, b.y - 2.5); ctx.lineTo(b.x - 1, b.y); ctx.lineTo(b.x - 5, b.y + 2.5); ctx.stroke();
  }
}

function renderGraph() {
  const data = activePreview;
  if (!data) return;
  const work = data.works.find(w => w.id === $('work-filter').value);
  const kind = $('relation-filter').value;
  const relevant = data.cases.filter(c => c.target === work?.id && (kind === 'all' ||
    (kind === 'positive' ? c.quotes.length : kind === 'scholar' ? c.people.length : c.use === kind)));
  const visible = relevant.slice(0, graphLimit);
  const area = $('graph-nodes');
  const detail = $('graph-detail');
  graphEdges = [];
  detail.hidden = true;
  $('graph-status').textContent = relevant.length ? `展示 ${visible.length} / ${relevant.length} 对相关引用 · 点击施引论文回放证据` : '切换代表作或关系类型可继续查看。';
  $('graph-more').hidden = visible.length === relevant.length;
  if (!visible.length) {
    area.replaceChildren(node('p', '此筛选条件下没有可展示的引用关系。', 'graph-empty')); drawEdges(); return;
  }
  const [workColumn, works] = graphColumn('代表作');
  const [paperColumn, papers] = graphColumn('施引论文');
  const [authorColumn, people] = graphColumn('已核实学者');
  const from = graphNode(work.title, `${work.pairs} 对 · ${work.year || '年份未标注'}`, 'target');
  works.append(from);
  const authorNodes = new Map();
  const paperNodes = new Map();
  for (const c of visible) {
    const personNote = c.people.length ? ` · ${c.people.join('、')}` : '';
    const paper = graphNode(c.citing.title, `${c.quotes.length ? '正向评价 · ' : ''}${uses[c.use] || c.use}${personNote}`, '', true);
    paperNodes.set(c.id, paper);
    paper.addEventListener('click', () => {
      activeCase = c.id;
      for (const [key, button] of paperNodes) button.setAttribute('aria-pressed', String(key === activeCase));
      detail.replaceChildren(caseRecord(c, {open: true})); detail.hidden = false;
      drawEdges();
    });
    papers.append(paper);
    graphEdges.push({key: c.id, from, to: paper, color: c.quotes.length ? '--accent' : '--cyan'});
    for (const name of c.people) {
      if (!authorNodes.has(name)) {
        const scholar = data.scholars.find(s => s.name === name);
        const author = graphNode(name, scholar?.honor || '已核实头衔', 'person');
        authorNodes.set(name, author); people.append(author);
      }
      graphEdges.push({key: c.id, from: paper, to: authorNodes.get(name), color: '--violet'});
    }
  }
  if (!authorNodes.size) people.append(node('p', '当前关系暂无已核实署名。', 'hint'));
  area.replaceChildren(workColumn, paperColumn, authorColumn);
  requestAnimationFrame(drawEdges);
}

for (const id of ['work-filter', 'relation-filter']) $(id).addEventListener('change', () => { graphLimit = 5; activeCase = undefined; renderGraph(); });
$('graph-more').addEventListener('click', () => { graphLimit += 6; renderGraph(); });
new ResizeObserver(drawEdges).observe($('graph'));

function disclosure(title) {
  const details = node('details'); details.append(node('summary', title)); return details;
}

function quoteBlock(quote, fallbackUrl) {
  const body = node('div', null, 'record-body');
  if (quote.text) body.append(node('p', quote.text));
  body.append(node('blockquote', quote.quote));
  const page = quote.page ? `PDF 第 ${quote.page} 页` : '原文位置';
  body.append(links([link(quote.url || quote.source_url || fallbackUrl, `${page} ↗`, null, true),
    quote.id ? node('span', quote.id, 'hint') : null]));
  if (quote.context) {
    const context = disclosure('展开原文上下文');
    context.append(node('p', quote.context)); body.append(context);
  }
  return body;
}

function replay(caseItem) {
  const record = disclosure('证据回放');
  let found = false;
  for (const [role, label] of [['body', '正文取证与验收'], ['identity', '作者身份核查']]) {
    const steps = caseItem.events?.[role] || [];
    if (!steps.length) continue;
    found = true;
    const list = node('ol');
    for (const step of steps) list.append(node('li', `${step.label}${step.detail ? ` · ${step.detail}` : ''}`));
    record.append(node('p', label, 'record-subheading'), list);
  }
  if (!found) record.append(node('p', '当前归档可核对原文和裁决摘要，未收录这条记录的时间线。'));
  return record;
}

function caseRecord(item, {open = false, quote = null} = {}) {
  const record = node('details', null, 'record');
  record.open = open;
  const title = node('summary');
  title.append(node('span', quote ? quoteKinds[quote.kind] : uses[item.use] || item.use, 'badge'),
    node('strong', item.citing.title, 'record-title'));
  const body = node('div', null, 'record-body');
  const target = activePreview.works.find(w => w.id === item.target);
  body.append(node('p', `引用 ${target?.title || item.target}${item.people.length ? ` · 已核实署名 ${item.people.join('、')}` : ''}`));
  if (item.claim) body.append(node('p', item.claim, 'muted'));
  const sources = quote ? [quote] : item.quotes.length ? item.quotes : item.evidence;
  for (const source of sources) body.append(quoteBlock(source, item.citing.source_url));
  body.append(replay(item));
  body.append(links([link(`${activePreview.report}#full-${encodeURIComponent(item.id)}`, '完整报告的逐篇记录 ↗', null, true),
    node('span', item.id, 'hint')]));
  record.append(title, body);
  return record;
}

function renderScholars() {
  const data = activePreview;
  $('scholar-count').textContent = `${data.scholars.length} 位`;
  const byPair = new Map(data.cases.map(c => [c.id, c]));
  const records = data.scholars.map(scholar => {
    const record = node('details', null, 'record');
    const heading = node('summary');
    if (scholar.portrait) heading.append(previewPortrait(scholar.portrait, scholar.name));
    heading.append(node('strong', scholar.name, 'record-title'), node('span', `${scholar.honor} · 共同署名 ${scholar.pairs.length} 对`, 'record-meta'));
    const body = node('div', null, 'record-body');
    body.append(links([link(scholar.official, '官方身份来源 ↗', null, true), link(scholar.profile, '作者档案 ↗', null, true)]));
    if (scholar.evidence?.quote) body.append(node('blockquote', scholar.evidence.quote));
    for (const key of scholar.pairs) if (byPair.has(key)) body.append(caseRecord(byPair.get(key)));
    record.append(heading, body);
    return record;
  });
  $('scholar-list').replaceChildren(...(records.length ? records : [node('p', '本轮暂无通过头衔或荣誉核查的施引学者。', 'hint')]));
}

function renderQuotes() {
  const items = activePreview.cases.flatMap(c => c.quotes.map(quote => caseRecord(c, {quote})));
  $('quote-count').textContent = `${activePreview.summary.strict_positive} 对`;
  $('quote-list').replaceChildren(...(items.length ? items : [node('p', '本轮暂无达到直接肯定、共同肯定或正向实验比较口径的引句。', 'hint')]));
}

initializeForm();
const priorRun = location.hash.match(/^#audit=([a-f0-9]{32})$/);
if (priorRun) {
  activeRun = priorRun[1];
  pollRun(activeRun, ++reportVersion);
} else loadSample('lu_chen', false);
