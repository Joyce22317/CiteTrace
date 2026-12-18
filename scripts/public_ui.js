"use strict";

const form = document.querySelector("#search");
const status = document.querySelector("#status");
const ids = ["institutions", "authors", "works", "citations"];
const panels = ids.map(id => document.getElementById(id));
const auditPanel = document.querySelector("#audit");
const auditForm = document.querySelector("#audit-form");
const auditResult = document.querySelector("#audit-result");
const auditStatus = document.querySelector("#audit-status");
const submissionFeedback = document.querySelector("#submission-feedback");
let auditToken;
let activeRequest;
let chosenIdentity = false;
const keyStorage = "citetrace-service-keys";
const keyFields = ["model_key", "tavily_key", "openalex_key"];
let savedKeys = {};
try {
  savedKeys = JSON.parse(localStorage.getItem(keyStorage) || "{}") || {};
} catch {}

function modelStorageKey() {
  return "model:" + auditForm.elements.service.value;
}

function persistKey(field) {
  const name = field === "model_key" ? modelStorageKey() : field;
  const value = auditForm.elements[field].value.trim();
  if (value) savedKeys[name] = value;
  else delete savedKeys[name];
  try { localStorage.setItem(keyStorage, JSON.stringify(savedKeys)); } catch {}
}

function restoreKey(field) {
  const name = field === "model_key" ? modelStorageKey() : field;
  auditForm.elements[field].value = savedKeys[name] || "";
}

for (const field of keyFields) {
  restoreKey(field);
  auditForm.elements[field].addEventListener("change", () => persistKey(field));
}
auditForm.elements.service.addEventListener("change", () => restoreKey("model_key"));
document.querySelector("#clear-saved-keys").addEventListener("click", () => {
  savedKeys = {};
  try { localStorage.removeItem(keyStorage); } catch {}
  keyFields.forEach(restoreKey);
  submissionMessage("已清除本浏览器保存的密钥。");
});

function node(tag, text) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  return element;
}

function button(label, action) {
  const element = node("button", label);
  element.type = "button";
  element.addEventListener("click", () => action(element));
  return element;
}

function markSelected(selected) {
  selected.closest("ul").querySelectorAll("button").forEach(option => {
    option.setAttribute("aria-pressed", String(option === selected));
  });
}

function openAlex(recordId, label) {
  const link = node("a", label);
  link.href = "https://openalex.org/" + encodeURIComponent(recordId);
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

function setStatus(message, error = false) {
  status.textContent = message;
  status.classList.toggle("error", error);
}

function submissionMessage(message = "") {
  submissionFeedback.textContent = message;
  submissionFeedback.hidden = !message;
}

function hideFrom(index) {
  for (const panel of panels.slice(index)) panel.hidden = true;
}

function compactName(value) {
  return value.toLowerCase().normalize("NFKD").replace(/[^\p{L}\p{N}]/gu, "");
}

function nameKeys(value) {
  const words = value.toLowerCase().match(/\p{L}+/gu) || [];
  return [compactName(value), compactName(words.sort().join(""))];
}

async function openAlexList(entity, params, signal) {
  const response = await fetch("https://api.openalex.org/" + entity + "?" + new URLSearchParams(params), {
    signal, credentials: "omit", referrerPolicy: "no-referrer"
  });
  if (!response.ok) throw new Error("OpenAlex 暂时无法返回结果，请稍后再试。");
  return response.json();
}

async function openAlexFallback(path, params, names, signal) {
  const short = id => id.split("/").at(-1);
  if (path === "institutions") {
    const data = await openAlexList("institutions", {
      search: params.name, per_page: 8,
      select: "id,display_name,display_name_acronyms,display_name_alternatives,geo"
    }, signal);
    const items = data.results.map(row => ({
      id: short(row.id), name: row.display_name,
      location: [row.geo?.city, row.geo?.country].filter(Boolean).join(" · "),
      exact: [row.display_name, ...(row.display_name_acronyms || []), ...(row.display_name_alternatives || [])]
        .some(value => compactName(value) === compactName(params.name))
    }));
    return {items: items.sort((a, b) => Number(b.exact) - Number(a.exact))};
  }
  if (path === "authors") {
    const keys = new Set(names.flatMap(nameKeys));
    const candidates = new Map();
    for (const name of names) {
      const data = await openAlexList("authors", {
        search: name, filter: "affiliations.institution.id:" + params.institution, per_page: 12,
        select: "id,display_name,display_name_alternatives,affiliations,works_count,cited_by_count,orcid,topics,last_known_institutions"
      }, signal);
      for (const row of data.results) {
        const id = short(row.id);
        if (candidates.has(id)) continue;
        const aliases = [row.display_name, ...(row.display_name_alternatives || [])];
        const years = (row.affiliations || []).filter(a => short(a.institution.id) === params.institution)
          .flatMap(a => a.years || []);
        candidates.set(id, {
          id, name: row.display_name, years: [...new Set(years)].sort(),
          topics: (row.topics || []).slice(0,2).map(t => t.display_name),
          recent: (row.last_known_institutions || []).slice(0,2).map(a => a.display_name),
          citations: row.cited_by_count,
          exact: aliases.flatMap(nameKeys).some(key => keys.has(key)), works: row.works_count, orcid: row.orcid
        });
      }
      const exact = [...candidates.values()].filter(row => row.exact);
      if (exact.length) return {items: exact};
    }
    return {items: [...candidates.values()].slice(0, 8)};
  }
  const field = path === "works" ? "authorships.author.id:" : "cites:";
  const data = await openAlexList("works", {
    filter: field + params.id, page: params.page, per_page: 10, sort: "cited_by_count:desc",
    select: "id,display_name,publication_year,cited_by_count,primary_location"
  }, signal);
  return {total: data.meta.count, items: data.results.map(row => ({
    id: short(row.id), title: row.display_name, year: row.publication_year, citations: row.cited_by_count,
    venue: row.primary_location?.source?.display_name
  }))};
}

async function request(path, params, loading, render) {
  activeRequest?.abort();
  const controller = new AbortController();
  activeRequest = controller;
  setStatus(loading);
  try {
    const response = await fetch("/api/" + path + "?" + new URLSearchParams(params), {
      signal: controller.signal
    });
    let data = await response.json();
    if (response.status === 503 && data.upstream === "openalex") {
      const query = data.institution ? {...params, name: data.institution} : params;
      data = await openAlexFallback(path, query, data.names, controller.signal);
    } else if (!response.ok) {
      throw new Error(data.error || "检索失败，请稍后重试。");
    }
    if (controller !== activeRequest) return;
    setStatus("");
    render(data);
  } catch (error) {
    if (controller === activeRequest && error.name !== "AbortError") {
      setStatus(error instanceof TypeError ? "网络连接中断，请重试。" : error.message, true);
    }
  }
}

function showRows(panel, items, title, meta, choice) {
  const rows = items.map(item => {
    const row = node("li");
    const detail = node("div");
    detail.append(openAlex(item.id, title(item)), node("small", meta(item)));
    row.append(detail);
    if (choice) row.append(choice(item));
    return row;
  });
  panel.querySelector("ul").replaceChildren(...rows);
  panel.hidden = false;
}

function showPapers(path, item, page = 1) {
  const works = path === "works";
  const panel = panels[works ? 2 : 3];
  if (page === 1 || works) hideFrom(works ? 2 : 3);
  request(path, {id: item.id, page}, works ? "正在检索发表论文…" : "正在检索直接引用…", data => {
    panel.querySelector("h2").textContent = works ? "发表论文 · " + item.name : "直接引用";
    const summary = data.total ? `共 ${data.total.toLocaleString()} 篇 · 按被引量排序` : "OpenAlex 暂无收录记录。";
    panel.querySelector("p").textContent = works ? summary : item.title + " · " + summary;
    showRows(panel, data.items, paper => paper.title || "未收录标题",
      paper => [paper.year, paper.venue, `被引 ${paper.citations.toLocaleString()}`].filter(Boolean).join(" · "),
      works ? paper => button("查看引用", selected => {
        markSelected(selected);
        showPapers("citations", paper);
      }) : null
    );
    const pages = Math.min(999, Math.ceil(data.total / 10));
    const pager = panel.querySelector(".pager");
    pager.replaceChildren();
    if (pages > 1) {
      const previous = button("上一页", () => showPapers(path, item, page - 1));
      const next = button("下一页", () => showPapers(path, item, page + 1));
      previous.disabled = page <= 1;
      next.disabled = page >= pages;
      pager.append(previous, node("small", `第 ${page} 页 / 共 ${pages} 页`), next);
    }
    panel.scrollIntoView({block: "start"});
  });
}

function courseCandidates(query, institution) {
  const names = new Set(nameKeys(query.name));
  return (query.presets || []).filter(person =>
    compactName(person.affiliation) === compactName(institution.name) &&
    [person.name, ...person.aliases].some(name => nameKeys(name).some(key => names.has(key)))
  ).map(courseAuthor);
}

function courseAuthor(person) {
  return {id: person.openalex_id, name: person.aliases[0] || person.name, homepage: person.homepage, course: person};
}

function searchAuthors(query, institution) {
  const known = courseCandidates(query, institution);
  if (!known.length) hideFrom(1);
  if (known.length && panels[1].hidden) showAuthors(query, institution, known);
  request("authors", {name: query.name, alias: query.alias || known[0]?.name || "", institution: institution.id}, "正在按机构查找作者…", data => {
    const items = known.map(item => ({...data.items.find(row => row.id === item.id), ...item}));
    items.push(...data.items.filter(row => !known.some(item => item.id === row.id)));
    if (!items.length) {
      setStatus(`${institution.name} 下暂无符合条件的作者。可补充论文署名或核对发表时使用的机构。`);
      return;
    }
    const pinned = known.length && !panels[1].hidden ? panels[1].querySelector("li") : null;
    if (pinned) {
      const list = panels[1].querySelector("ul");
      const rest = items.slice(known.length);
      showAuthors(query, institution, rest, false);
      list.prepend(pinned);
      return;
    }
    showAuthors(query, institution, items);
  });
}

const portraitRequests = new Map();
async function loadPortrait(item) {
  if (!portraitRequests.has(item.id)) {
    const query = new URLSearchParams({id:item.id, orcid:item.orcid || ""});
    const result = fetch("/api/portrait?" + query).then(response => response.ok ? response.json() : {});
    if (portraitRequests.size >= 32) portraitRequests.delete(portraitRequests.keys().next().value);
    portraitRequests.set(item.id, result);
    try {
      if (!(await result).data) portraitRequests.delete(item.id);
    } catch (error) {
      portraitRequests.delete(item.id);
      throw error;
    }
    return result;
  }
  return portraitRequests.get(item.id);
}

function yearRanges(years) {
  const runs = [];
  for (const year of years || []) {
    const last = runs.at(-1);
    if (last && last[1] + 1 === year) last[1] = year;
    else runs.push([year, year]);
  }
  return runs.map(([a,b]) => a === b ? String(a) : a + "–" + b).join("、");
}

function examplePapers(item) {
  const details = node("details");
  const list = node("div");
  details.append(node("summary", item.course ? "预览身份核对论文" : "预览该机构署名论文"), list);
  details.addEventListener("toggle", async () => {
    if (!details.open || details.dataset.ready) return;
    details.dataset.ready = "true";
    list.textContent = "正在获取论文…";
    try {
      const params = new URLSearchParams({id:item.id, institution:item.institution || ""});
      const response = await fetch("/api/examples?" + params);
      const result = await response.json();
      if (!response.ok) throw new Error();
      if (result.fallback) {
        const data = await openAlexList("works", {filter:result.fallback, per_page:6,
          select:"id,title,publication_year,authorships", sort:"cited_by_count:desc"});
        result.items = data.results.filter(work => work.authorships.some(a =>
          a.author.id?.endsWith("/" + item.id) && (!result.institution ||
          a.institutions.some(org => org.id?.endsWith("/" + result.institution)))))
          .map(work => ({id:work.id.split("/").at(-1), title:work.title, year:work.publication_year}));
      }
      list.replaceChildren();
      if (!result.items.length) list.textContent = "未核对到符合条件的署名，可查看全部论文。";
      for (const work of result.items.slice(0,2)) {
        list.append(openAlex(work.id, (work.year || "年份未知") + " · " + work.title));
      }
    } catch {
      delete details.dataset.ready;
      list.textContent = "暂时无法取得论文，重新展开可重试。";
    }
  });
  return details;
}

function candidateInfo(item, info) {
  const title = info.firstElementChild;
  info.replaceChildren(title);
  if (item.course || item.exact === false) {
    info.append(node("em", item.course ? "授课老师" : "近似姓名"));
  }
  const meta = [item.works != null && item.works.toLocaleString() + " 篇论文",
    item.citations != null && "被引 " + item.citations.toLocaleString() + " 次"].filter(Boolean);
  if (meta.length) info.append(node("small", "索引记录　" + meta.join("　·　")));
  const labels = node("div");
  labels.className = "author-topics";
  for (const topic of (item.course ? item.course.work_keywords.slice(0, 2) : item.topics || [])) labels.append(node("span", topic));
  info.append(labels);
  if (item.years?.length) info.append(node("small", "该机构署名年份　" + yearRanges(item.years)));
  if (!item.course && item.recent?.length) info.append(node("small", "近期署名机构　" + item.recent.join(" · ")));
  if (item.course) {
    const home = node("a", "学院主页 ↗");
    home.href = item.homepage;
    home.target = "_blank";
    home.rel = "noopener noreferrer";
    const line = node("small", item.course.affiliation + "　");
    line.append(home);
    info.append(line);
  }
  const refs = node("small");
  refs.append(node("span", item.id));
  if (item.orcid && /^(https:\/\/orcid\.org\/)?\d{4}-\d{4}-\d{4}-\d{3}[\dX]$/.test(item.orcid)) {
    const id = item.orcid.split("/").at(-1);
    const orcid = node("a", "ORCID " + id);
    orcid.href = "https://orcid.org/" + id;
    orcid.target = "_blank";
    orcid.rel = "noopener noreferrer";
    refs.append("　", orcid);
  }
  info.append(refs, examplePapers(item));
}

function candidatePhotos(items) {
  const queue = [];
  panels[1].querySelectorAll(".results li").forEach((row, index) => {
    const item = items[index];
    const info = row.firstElementChild;
    candidateInfo(item, info);
    const box = node("div");
    box.className = "candidate-info";
    const initials = item.name.split(/[, ]+/).filter(Boolean).slice(0, 2).map(w => w[0]).join("");
    const badge = node("span", initials.toUpperCase());
    badge.className = "candidate-photo";
    box.append(badge, info);
    row.prepend(box);
    queue.push({badge, item});
  });
  async function load() {
    while (queue.length) {
      const {badge, item} = queue.shift();
      if (!badge.isConnected) return;
      try {
        const photo = await loadPortrait(item);
        if (!photo.data || !photo.source?.startsWith("https://")) continue;
        const img = new Image();
        img.alt = item.name;
        img.src = photo.data;
        await img.decode();
        const link = node("a");
        link.href = photo.source;
        link.rel = "noopener noreferrer";
        link.target = "_blank";
        link.title = "查看照片来源";
        link.append(img);
        badge.replaceChildren(link);
      } catch { /* Source unavailable. Keep initials and all author actions. */ }
    }
  }
  const workers = Math.min(3, queue.length);
  for (let i = 0; i < workers; i++) load();
}

function showAuthors(query, institution, items, scroll = true) {
  panels[1].querySelector("h2").textContent = "确认作者 · " + institution.name;
  showRows(panels[1], items, item => item.course ? item.course.name + " · " + item.name : item.name,
    () => "", item => {
    const actions = node("div");
    actions.className = "actions";
    actions.append(button("查看论文", () => showPapers("works", item)),
      item.course ? button("选择并调研", () => startCourse(item.course, false))
        : button("选择并调研", () => {
          resetIdentity();
          selectPreset(customButton);
          chooseAudit(query, institution, item, false);
          auditForm.elements.source.value = "openalex";
          auditForm.elements.source.dispatchEvent(new Event("change", {bubbles:true}));
          auditForm.requestSubmit();
        }));
    return actions;
  });
  candidatePhotos(items.map(item => ({...item, institution:institution.id})));
  if (scroll) panels[1].scrollIntoView({block: "nearest"});
}

form.addEventListener("submit", event => {
  event.preventDefault();
  const query = {
    name: document.querySelector("#name").value.trim(),
    alias: document.querySelector("#alias").value.trim()
  };
  const institution = document.querySelector("#institution").value.trim();
  hideFrom(0);
  if (!institution) {
    setStatus("查找作者候选时请填写机构。已有主页、ORCID 或作者 ID 时，也可直接发起调查。");
    return;
  }
  const school = ["上海交通大学","上海交大","上交","上交大","sjtu","shanghaijiaotonguniversity"]
    .includes(compactName(institution)) ? "Shanghai Jiao Tong University" : institution;
  if (school === "Shanghai Jiao Tong University") {
    request("presets", {}, "正在核对授课老师…", data => {
      query.presets = data.items;
      const known = courseCandidates(query, {name:school});
      if (known.length) showAuthors(query, {name:school}, known);
      searchSchool(query, school);
    });
    return;
  }
  searchSchool(query, school);
});

function searchSchool(query, institution) {
  request("institutions", {name: institution}, "正在查找机构…", data => {
    if (!data.items.length) {
      setStatus("OpenAlex 未找到该机构，请尝试全称或英文名称。");
      return;
    }
    const exact = data.items.filter(item => item.exact);
    const options = exact.length === 1 ? exact : data.items;
    showRows(panels[0], options, item => item.name, item => item.location,
      item => button("选择机构", selected => {
        markSelected(selected);
        searchAuthors(query, item);
      }));
    if (exact.length === 1) panels[0].querySelector("button").click();
  });
}

let fixedSample = false;
const sampleFields = [...auditForm.querySelectorAll(
  '#filters input, #filters select, [name="source"], [name="author_id"], [name^="work_"][type="number"], [name^="cite_"]'
)];
function setFixedSample(active) {
  fixedSample = active;
  for (const field of sampleFields) field.disabled = active;
}

function startCourse(data, shortcut) {
  activeRequest?.abort();
  setStatus("");
  const preset = document.querySelector('[data-preset="' + data.key + '"]');
  selectPreset(preset);
  for (const [key, value] of Object.entries(data.plan)) auditForm.elements[key].value = value;
  setFixedSample(shortcut);
  for (const key of ["work_keywords", "focus"]) {
    const field = auditForm.elements[key];
    field.value = key === "focus" ? data.focus : data.work_keywords.join(", ");
    field.dataset.presetValue = field.value;
  }
  const query = {name: data.name};
  const institution = {name: data.affiliation};
  const author = courseAuthor(data);
  if (shortcut) showAuthors(query, institution, [author], false);
  chooseAudit(query, institution, author, false);
  auditForm.elements.source.value = "openalex";
  auditForm.elements.source.dispatchEvent(new Event("change", {bubbles:true}));
  auditForm.elements.catalog_only.checked = !shortcut;
  auditForm.elements.catalog_only.dispatchEvent(new Event("change", {bubbles:true}));
  auditForm.dispatchEvent(new Event("input", {bubbles:true}));
}

for (const preset of document.querySelectorAll("[data-preset]")) {
  preset.addEventListener("click", () => {
    hideFrom(0);
    const key = preset.dataset.preset;
    request("preset", {id:key}, "正在载入授课老师…", data => startCourse({...data, key}, true));
  });
}

function selectPreset(selected) {
  document.querySelectorAll("[data-preset],#custom-scholar").forEach(button => {
    button.setAttribute("aria-pressed", String(button === selected));
  });
}

function resetIdentity() {
  setFixedSample(false);
  chosenIdentity = false;
  for (const key of ["work_keywords", "focus"]) {
    const field = auditForm.elements[key];
    if (field.value === field.dataset.presetValue) field.value = "";
    delete field.dataset.presetValue;
  }
  auditForm.elements.author_id.value = "";
  auditForm.elements.orcid.value = "";
  auditForm.elements.homepage.value = "";
  auditForm.elements.s2_id.value = "";
  document.querySelector("#audit-scholar").textContent = "";
}

const customButton = document.querySelector("#custom-scholar");
customButton.addEventListener("click", () => {
  form.reset();
  resetIdentity();
  submissionMessage();
  selectPreset(customButton);
  activeRequest?.abort();
  setStatus("");
  hideFrom(0);
  document.querySelector("#name").focus();
});
for (const field of ["name", "institution", "alias"]) {
  document.getElementById(field).addEventListener("input", () => {
    activeRequest?.abort();
    hideFrom(0);
    setStatus("");
    if (chosenIdentity) resetIdentity();
    submissionMessage();
    selectPreset(customButton);
  });
}

function chooseAudit(query, institution, author, scroll = true) {
  chosenIdentity = true;
  document.querySelector("#name").value = query.name;
  document.querySelector("#institution").value = institution.name;
  document.querySelector("#alias").value = author.name;
  auditForm.elements.author_id.value = author.id;
  auditForm.elements.orcid.value = author.orcid || "";
  auditForm.elements.homepage.value = author.homepage || "";
  document.querySelector("#audit-scholar").textContent = author.name + " · " + institution.name + " · " + author.id;
  submissionMessage();
  if (!auditToken) auditStatus.textContent = "已确认作者，点击「开始调研」后将显示进度。";
  if (scroll) auditPanel.scrollIntoView({block: "start"});
}

const calendarYear = new Date().getFullYear();
auditForm.elements.work_to.value = calendarYear;
auditForm.elements.cite_to.value = calendarYear;
auditForm.elements.source.addEventListener("change", event => {
  document.querySelector("#s2-field").hidden = event.target.value !== "semantic_scholar";
  document.querySelector("#oa-field").hidden = event.target.value !== "openalex";
});
auditForm.elements.catalog_only.addEventListener("change", event => {
  const required = !event.target.checked;
  auditForm.elements.model_key.required = required;
  document.querySelector("#services").open = required;
});

const fileLabels = {
  "report.html": "学术影响力调查报告",
  "report.zip": "完整报告 ZIP（含证据快照）",
  "summary.json": "学术影响力统计",
  "quotes.json": "评价原句与上下文",
  "link-check.json": "学者链接核查结果",
  "evidence.json": "结构化证据表",
  "coverage.json": "覆盖统计",
  "events.json": "过程与决策记录",
  "actions.json": "调用记录",
  "failures.json": "失败记录",
  "catalog.json": "代表作与候选筛选记录",
  "effective-config.json": "调查输入与预算",
  "identity-resolution.json": "作者消歧记录",
  "report-check.json": "证据回查结果",
  "original/report.html": "原始系统报告"
};

async function pollAudit(token) {
  auditToken = token;
  auditResult.hidden = false;
  const list = auditResult.querySelector("ul");
  try {
    const response = await fetch("/api/audits/" + token);
    const data = await response.json();
    if (auditToken !== token) return;
    if (!response.ok) throw new Error("调研链接失效或结果已过期。");
    renderProgress(data);
    if (data.status === "running") {
      auditStatus.textContent = data.phase + "…";
      setTimeout(() => { if (auditToken === token) pollAudit(token); }, 5000);
      return;
    }
    auditStatus.textContent = data.status === "complete"
      ? (data.catalog_only ? "身份与候选论文检索完成。" : "调查完成，报告已通过证据回查。") : data.message;
    const available = Object.keys(fileLabels).filter(name => data.files.includes(name));
    list.replaceChildren(...available.map(file => {
      const item = node("li");
      const link = node("a", fileLabels[file]);
      link.href = "/audits/" + token + "/" + file;
      item.append(link);
      return item;
    }));
  } catch (error) {
    if (auditToken === token) {
      auditStatus.textContent = error instanceof TypeError ? "暂时无法读取状态。" : error.message;
      list.replaceChildren(button("重新检查", () => pollAudit(token)));
    }
  }
}

const activityLabels = {
  tool_result: "工具返回", verdict: "验收裁决", model_blocked: "模型调用中止",
  catalog_blocked: "候选检索中止", run_started: "任务启动", step_budget_exhausted: "补查步数耗尽"
};
const toolLabels = {
  fetch_fulltext: "获取全文", locate_citation: "定位引文", read_span: "扩读上下文",
  find_open_version: "查找公开版本", lookup_official: "核查官方身份", resolve_author: "核对作者身份"
};
function renderProgress(data) {
  const counts = data.counts || {};
  auditResult.querySelectorAll("[data-count]").forEach(metric => {
    metric.textContent = counts[metric.dataset.count] || 0;
  });
  const progress = document.querySelector("#audit-progress");
  progress.max = counts.tasks || 1;
  progress.value = counts.finished || 0;
  document.querySelector("#audit-tasks").textContent = counts.tasks
    ? `${counts.finished} / ${counts.tasks} 个正文及身份子任务已结束` : "";
  const steps = (data.activity || []).map(event => node("li",
    [activityLabels[event.kind], toolLabels[event.message] || event.message].filter(Boolean).join(" · ")));
  document.querySelector("#audit-activity").replaceChildren(...steps);
}

const historyKey = "citetrace-runs";
let recent = [];
try {
  recent = JSON.parse(localStorage.getItem(historyKey) || "[]").filter(item =>
    item && /^[a-f0-9]{32}$/.test(item.id) && Date.now() - item.at < 24 * 60 * 60 * 1000);
} catch {}

function renderHistory() {
  const panel = document.querySelector("#run-history");
  panel.hidden = recent.length === 0;
  panel.querySelector("ul").replaceChildren(...recent.map(record => {
    const item = node("li");
    const link = node("a", record.name + " · " + new Date(record.at).toLocaleString("zh-CN"));
    link.href = "#audit=" + record.id;
    link.addEventListener("click", () => {
      auditResult.querySelector("ul").replaceChildren();
      renderProgress({});
      pollAudit(record.id);
    });
    item.append(link);
    return item;
  }));
}
renderHistory();

auditForm.addEventListener("input", () => submissionMessage());
auditForm.addEventListener("invalid", event => {
  const field = event.target;
  const details = field.closest("details");
  if (details) details.open = true;
  const label = field.labels?.[0]?.firstChild?.textContent.trim();
  submissionMessage(label ? `${label}：${field.validationMessage}` : field.validationMessage);
}, true);

auditForm.addEventListener("submit", async event => {
  event.preventDefault();
  const submit = auditForm.querySelector('button[type="submit"]');
  if (submit.disabled) return;
  const payload = {
    ...Object.fromEntries(new FormData(auditForm)),
    name: document.querySelector("#name").value.trim(),
    affiliation: document.querySelector("#institution").value.trim(),
    author_name: document.querySelector("#alias").value.trim(),
    catalog_only: auditForm.elements.catalog_only.checked
  };
  if (fixedSample) {
    payload.campus_sample = "on";
    // Disabled controls are omitted by FormData.
    for (const field of sampleFields) payload[field.name] = field.value;
  }
  for (const input of auditForm.querySelectorAll('input[type="number"]')) payload[input.name] = input.valueAsNumber;
  auditResult.hidden = false;
  if (!payload.name) {
    submissionMessage("请在上方填写学者姓名。");
    document.querySelector("#name").focus();
    return;
  }
  if (![payload.affiliation, payload.homepage, payload.orcid,
                        payload.source === "openalex" ? payload.author_id : payload.s2_id].some(value => value?.trim())) {
    submissionMessage("请填写所属机构、个人主页、ORCID 或对应文献来源的作者 ID。");
    document.querySelector("#institution").focus();
    return;
  }
  submissionMessage("正在提交调查…");
  keyFields.forEach(persistKey);
  submit.disabled = true;
  try {
    const response = await fetch("/api/audits", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload)});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    recent = [{id: data.id, name: payload.name, at: Date.now()}, ...recent].slice(0, 10);
    try { localStorage.setItem(historyKey, JSON.stringify(recent)); } catch {}
    renderHistory();
    submissionMessage();
    auditResult.querySelector("ul").replaceChildren();
    renderProgress({});
    history.replaceState(null, "", "#audit=" + data.id);
    auditResult.scrollIntoView({block: "start"});
    pollAudit(data.id);
  } catch (error) {
    submissionMessage(error instanceof TypeError ? "提交失败，请检查网络。" : error.message);
  } finally {
    submit.disabled = false;
  }
});

const previousAudit = location.hash.match(/^#audit=([a-f0-9]{32})$/);
if (previousAudit) pollAudit(previousAudit[1]);

function updateScope() {
  const fields = auditForm.elements;
  const put = (key, value) => { document.getElementById("plan-" + key).textContent = value; };
  const count = input => input.validity.valid ? input.valueAsNumber : 0;
  const reps = count(fields.representatives);
  const limit = count(fields.candidates_per_work);
  put("reps", reps || "—");
  put("limit", limit || "—");
  put("total", reps * limit || "—");
  put("source", fields.source.selectedOptions[0].textContent);
  put("works", (fields.work_from.value || "…") + " – " + (fields.work_to.value || "…"));
  put("cites", (fields.cite_from.value || "…") + " – " + (fields.cite_to.value || "…"));
  put("mode", (fixedSample ? "固定样本 · " : "") + (fields.catalog_only.checked ? "仅检索候选论文" : "完整证据调研"));
}
auditForm.addEventListener("input", updateScope);
auditForm.addEventListener("change", updateScope);
updateScope();

function campusView(container, rows) {
  const make = (tag, parent, label = "") => {
    const el = document.createElement(tag);
    el.textContent = label;
    parent.append(el);
    return el;
  };
  container.replaceChildren();
  const person = make("select", container);
  const category = make("select", container);
  const searchBox = make("input", container);
  searchBox.placeholder = "检索作者、论文、证据或头衔";
  for (const [field, all, key] of [[person, "全部老师", "name"], [category, "全部分类", "label"]]) {
    make("option", field, all).value = "";
    for (const item of new Set(rows.map(r => r[key]))) make("option", field, item);
  }
  const summary = make("p", container);
  const list = make("div", container);
  function link(parent, text, url) {
    const a = make("a", parent, text);
    if (/^https:\/\//.test(url)) {
      a.href = url;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
    }
  }
  const index = rows.map(r => JSON.stringify(r).toLowerCase());
  function draw() {
    list.replaceChildren();
    const subset = rows.filter((r,i) => (!person.value || r.name === person.value) &&
      (!category.value || r.label === category.value) && index[i].includes(searchBox.value.trim().toLowerCase()));
    summary.textContent = subset.length + " 篇施引论文 · " + subset.filter(r=>r.quote).length +
      " 篇有正文定位 · " + subset.filter(r=>r.label==="明确好评").length + " 篇明确好评";
    for (const r of subset) {
      const item = make("details", list);
      make("summary", item, r.name + " · " + r.label + " ｜ " + r.title);
      make("p", item, "代表作  " + r.target);
      link(item, r.year + " · OpenAlex 记录 ↗", r.id);
      make("p", item, r.reason);
      if (r.quote) make("blockquote", item, r.quote);
      link(item, r.page ? "查看原文 · 第 " + r.page + " 页 ↗" : "检索版本 ↗", r.url);
      for (const [name,url] of r.honors) link(make("p", item), name, url);
      make("p", item, "署名顺序与 OpenAlex 指标");
      for (const [i,a] of r.authors.entries()) {
        link(make("div",item), (i+1) + ". " + a[0] + " · " + a[2], a[1]);
      }
    }
  }
  for (const f of [person,category,searchBox]) f.addEventListener("input",draw);
  draw();
}

document.querySelector("#campus-file").addEventListener("change",async event => {
  const results = document.querySelector("#campus-results");
  try {
    const file = event.target.files[0];
    if (!file) return;
    const rows = JSON.parse(await file.text());
    campusView(results,rows);
  } catch {
    results.textContent = "无法读取，请选择 campus-replay.json。";
  }
});
