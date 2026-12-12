"use strict";

const form = document.querySelector("#search");
const status = document.querySelector("#status");
const ids = ["institutions", "authors", "works", "citations"];
const panels = ids.map(id => document.getElementById(id));
const auditPanel = document.querySelector("#audit");
const auditForm = document.querySelector("#audit-form");
const auditResult = document.querySelector("#audit-result");
const auditStatus = document.querySelector("#audit-status");
let subject;
let auditToken;
let activeRequest;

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

function hideFrom(index) {
  for (const panel of panels.slice(index)) panel.hidden = true;
  if (index <= 1) auditPanel.hidden = true;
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
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "检索失败，请稍后重试。");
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

function searchAuthors(query, institution) {
  hideFrom(1);
  request("authors", {...query, institution: institution.id}, "正在按机构查找作者…", data => {
    if (!data.items.length) {
      setStatus(`${institution.name} 下暂无符合条件的作者。可补充论文署名或核对发表时使用的机构。`);
      return;
    }
    showAuthors(query, institution, data.items);
  });
}

function showAuthors(query, institution, items) {
  panels[1].querySelector("h2").textContent = "确认作者 · " + institution.name;
  showRows(panels[1], items, item => item.name, item => item.homepage ? "课程快捷入口" : [
    item.exact ? "" : "姓名近似，请核对",
    item.years.length ? `机构记录 ${item.years.join("、")}` : "",
    `论文 ${item.works.toLocaleString()} 篇`,
    item.orcid
  ].filter(Boolean).join(" · "), item => {
    const actions = node("div");
    actions.className = "actions";
    actions.append(button("查看论文", () => showPapers("works", item)),
      button("发起证据调研", () => chooseAudit(query, institution, item)));
    return actions;
  });
  panels[1].scrollIntoView({block: "nearest"});
}

form.addEventListener("submit", event => {
  event.preventDefault();
  const query = {
    name: document.querySelector("#name").value.trim(),
    alias: document.querySelector("#alias").value.trim()
  };
  const institution = document.querySelector("#institution").value.trim();
  hideFrom(0);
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
});

for (const preset of document.querySelectorAll("[data-preset]")) {
  preset.addEventListener("click", () => {
    hideFrom(0);
    request("preset", {id: preset.dataset.preset}, "正在载入授课老师…", data => {
      document.querySelector("#name").value = data.name;
      document.querySelector("#institution").value = data.affiliation;
      document.querySelector("#alias").value = data.aliases[0] || "";
      showAuthors({name: data.name}, {name: data.affiliation}, [{
        id: data.openalex_id, name: data.aliases[0] || data.name, homepage: data.homepage
      }]);
    });
  });
}

function chooseAudit(query, institution, author) {
  subject = {name: query.name, author_name: author.name, affiliation: institution.name, author_id: author.id};
  auditForm.elements.orcid.value = author.orcid || "";
  auditForm.elements.homepage.value = author.homepage || "";
  document.querySelector("#audit-scholar").textContent = author.name + " · " + institution.name + " · " + author.id;
  auditPanel.hidden = false;
  auditPanel.scrollIntoView({block: "start"});
}

const calendarYear = new Date().getFullYear();
auditForm.elements.work_to.value = calendarYear;
auditForm.elements.cite_to.value = calendarYear;
auditForm.elements.source.addEventListener("change", event => {
  document.querySelector("#s2-field").hidden = event.target.value !== "semantic_scholar";
});

const fileLabels = {
  "report.html": "中文调研报告与影响力看板",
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
    if (data.status === "running") {
      auditStatus.textContent = data.phase + "…";
      setTimeout(() => { if (auditToken === token) pollAudit(token); }, 5000);
      return;
    }
    auditStatus.textContent = data.status === "complete" ? "调查完成，报告已通过证据回查。" : data.message;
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

auditForm.addEventListener("submit", async event => {
  event.preventDefault();
  const submit = auditForm.querySelector('button[type="submit"]');
  const payload = {...subject, ...Object.fromEntries(new FormData(auditForm))};
  for (const input of auditForm.querySelectorAll('input[type="number"]')) payload[input.name] = input.valueAsNumber;
  auditResult.hidden = false;
  auditResult.querySelector("ul").replaceChildren();
  auditStatus.textContent = "正在提交调查…";
  submit.disabled = true;
  try {
    const response = await fetch("/api/audits", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload)});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    auditForm.elements.model_key.value = "";
    auditForm.elements.tavily_key.value = "";
    history.replaceState(null, "", "#audit=" + data.id);
    auditResult.scrollIntoView({block: "start"});
    pollAudit(data.id);
  } catch (error) {
    auditStatus.textContent = error instanceof TypeError ? "提交失败，请检查网络。" : error.message;
  } finally {
    submit.disabled = false;
  }
});

const previousAudit = location.hash.match(/^#audit=([a-f0-9]{32})$/);
if (previousAudit) pollAudit(previousAudit[1]);
