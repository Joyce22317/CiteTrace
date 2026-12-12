"use strict";

const form = document.querySelector("#search");
const status = document.querySelector("#status");
const ids = ["institutions", "authors", "works", "citations"];
const panels = ids.map(id => document.getElementById(id));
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
    panels[1].querySelector("h2").textContent = "确认作者 · " + institution.name;
    showRows(panels[1], data.items, item => item.name, item => [
      item.exact ? "" : "姓名近似，请核对",
      item.years.length ? `机构记录 ${item.years.join("、")}` : "",
      `论文 ${item.works.toLocaleString()} 篇`,
      item.orcid
    ].filter(Boolean).join(" · "), item => button("查看论文", selected => {
      markSelected(selected);
      showPapers("works", item);
    }));
    panels[1].scrollIntoView({block: "nearest"});
  });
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
