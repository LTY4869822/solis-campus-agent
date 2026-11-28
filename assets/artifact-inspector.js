"use strict";

const ArtifactInspector = (function () {
  const project = () => (ui.page === "studio" ? state.projects[ui.pid] : null);
  const fileOrigins = {
    chat: "队聊附件",
    upload: "成员上传",
    agent: "Agent 归档",
  };
  const toolsButton = (action, label, glyph) =>
    `<button class="inspect-tool" data-review="${action}" aria-label="${label}" title="${label}">${icon(glyph)}</button>`;
  function webAddress(raw) {
    try {
      const url = new URL(raw);
      if (
        ["https:", "http:"].includes(url.protocol) &&
        !url.username &&
        !url.password
      )
        return url;
    } catch {}
    return null;
  }
  function sources(p) {
    const items = [];
    const known = new Set();
    const event = getEvent(p.event);
    function link(raw, title, meta, note) {
      const url = webAddress(raw);
      if (!url || known.has(url.href)) return;
      known.add(url.href);
      items.push({
        url: url.href,
        title,
        meta,
        note,
        address: url.host + url.pathname.replace(/\/$/, ""),
        glyph: url.hostname === "github.com" ? "code" : "compass",
      });
    }
    const files = new Map(p.files.map((f) => [f.id, f]));
    for (const ref of p.inputFiles || []) {
      const file = files.get(ref.file);
      if (file)
        items.push({
          file,
          title: file.name,
          meta: `当前对话 · ${ref.wasRead ? "Agent 已读取摘录" : "仅引用文件信息"} · v${file.version}`,
          glyph: "paperclip",
        });
    }
    for (const saved of [...(p.sources || [])].reverse())
      link(saved.url, saved.title, `${saved.author} 添加`, saved.note);
    link(
      event.evidenceUrl && event.evidenceUrl !== event.url
        ? event.evidenceUrl
        : "",
      "赛事公告",
      "赛期依据",
      "",
    );
    link(event.home || event.url, "赛事官网", "赛事目录", "");
    return items;
  }
  function sourceRow(item, full) {
    const title = full ? item.title : item.file ? item.title : item.address;
    const meta = full
      ? `<small>${str([item.meta, item.address].filter(Boolean).join(" · "))}</small>${item.note ? `<span class="source-note">${str(item.note)}</span>` : ""}`
      : "";
    const inner = `${icon(item.glyph)}<span class="source-copy"><b>${str(title)}</b>${meta}</span>${full ? icon(item.file ? "chevron-right" : "arrow-up-right") : ""}`;
    const tip = str(
      [item.title, item.meta, item.url].filter(Boolean).join(" · "),
    );
    return item.file
      ? `<button class="source-row" data-space="preview" data-id="${str(item.file.id)}" data-work-file="${str(item.file.id)}" draggable="true" title="${tip}">${inner}</button>`
      : `<a class="source-row" href="${str(item.url)}" title="${tip}" target="_blank" rel="noopener noreferrer">${inner}</a>`;
  }
  function card(p) {
    const refs = sources(p),
      title = p.workTitle || getEvent(p.event).alias || getEvent(p.event).name;
    return `<section class="inspect-card" aria-label="项目变更与来源"><div class="inspect-title"><strong title="${str(title)}">${str(title)}</strong><button class="inspect-tool inspect-more" data-review="options" aria-label="项目产物选项" title="项目产物选项">···</button></div>
      <button class="changes-entry" data-review="changes">${icon("timeline")}<span>变更</span><small>${p.files.length}</small>${icon("chevron-right")}</button>
      <div class="sources-title"><strong>来源</strong>${toolsButton("add", "添加来源", "plus")}</div>
      <div class="source-shortlist">${
        refs
          .slice(0, 3)
          .map((s) => sourceRow(s, false))
          .join("") || '<p class="inspect-muted">尚无参考来源</p>'
      }</div>
      <button class="all-sources" data-review="sources">${icon("list-details")}查看全部来源${refs.length ? `<small>${refs.length}</small>` : ""}</button></section>`;
  }
  function sourcesList(p, term = "") {
    const query = term.toLowerCase().trim();
    return (
      sources(p)
        .filter((s) =>
          [s.title, s.url, s.meta, s.note]
            .join(" ")
            .toLowerCase()
            .includes(query),
        )
        .map((s) => sourceRow(s, true))
        .join("") || '<p class="inspect-muted">没有匹配的来源</p>'
    );
  }
  function showSources(p) {
    modal(
      content(
        "项目来源",
        `<div class="sources-browser" data-room="${str(p.room)}"><div class="source-search"><label class="picker-search">${icon("search")}<input id="source-filter" placeholder="搜索来源" aria-label="搜索来源"></label><button class="button" data-review="add">${icon("plus")}添加来源</button></div><div class="all-source-list">${sourcesList(p)}</div></div>`,
      ),
    );
  }
  function addSource(p) {
    modal(
      content(
        "添加项目来源",
        `<form class="source-form" data-room="${str(p.room)}"><label>链接<input name="url" type="url" maxlength="2000" placeholder="https://" autocomplete="url" required></label><label>名称 <small>选填</small><input name="title" maxlength="120" placeholder="例如：官方提交指南"></label><label>备注 <small>选填，供队友和 Agent 参考</small><textarea rows="3" maxlength="400" name="note"></textarea></label><p class="form-error" role="status"></p><button class="button" type="submit">保存来源</button></form>`,
      ),
    );
    $(".source-form input").focus();
  }
  function versions(p) {
    return [...p.files]
      .reverse()
      .map(
        (f) =>
          `<button data-review="version" data-id="${str(f.id)}" class="version-row"><span class="version-kind ${f.version > 1 ? "modified" : ""}">${f.version > 1 ? "M" : "A"}</span><span><b>${str(f.name)}</b><small>v${f.version || 1} · ${str(f.author || "项目成员")}</small></span></button>`,
      )
      .join("");
  }
  function collectReply(p) {
    const done = (p.agentRuns || []).filter((r) =>
      ["ready", "applied", "dismissed"].includes(r.status),
    );
    const rows = done
      .map(
        (r) =>
          `<button class="source-row" ${r.artifact ? `data-space="preview" data-id="${str(r.artifact)}"` : `data-review="save-reply" data-id="${r.id}"`}> ${icon("sparkles")}<span class="source-copy"><b>${str(r.prompt)}</b><small>${str(formatStamp(r.created))} · ${r.artifact ? "查看已保存产物" : "保存为 Markdown"}</small></span>${icon("chevron-right")}</button>`,
      )
      .join("");
    modal(
      content(
        "收录当前对话的答复",
        `<div class="all-source-list">${rows || '<p class="inspect-muted">当前对话还没有已完成的答复。</p>'}</div>`,
      ),
    );
  }
  function showChanges(p, id) {
    const latest = p.files.at(-1);
    modal(
      content(
        "版本变更",
        `<div class="review-layout" data-room="${str(p.room)}">${latest ? `<nav class="versions-list" aria-label="选择文件版本">${versions(p)}</nav><section class="version-detail" aria-live="polite"></section>` : '<p class="inspect-muted">上传第一份文件后，这里会记录它的版本和内容变更。</p>'}</div>`,
      ),
    );
    if (latest) loadVersion(p, id || latest.id);
  }
  function bytes(size) {
    if (size < 1024) return size + " B";
    return size < 1048576
      ? (size / 1024).toFixed(1) + " KB"
      : (size / 1048576).toFixed(1) + " MB";
  }
  function diffView(diff) {
    const names = {
      binary: "此格式可对照原文件、大小和内容指纹。",
      large: "文件较大，可打开两个版本分别查看。",
      identical: "两个版本的文件内容完全相同。",
      encoding: "文本行相同，原始字节有变化。",
    };
    if (diff.mode !== "text")
      return `<p class="diff-notice">${str(names[diff.mode] || "")}</p>`;
    return `<pre class="patch-lines" tabindex="0" aria-label="逐行差异">${diff.lines
      .map((line) => {
        const kind = line.startsWith("@@")
          ? "hunk"
          : line.startsWith("+")
            ? "add"
            : line.startsWith("-")
              ? "remove"
              : "context";
        return `<span class="patch-${kind}">${str(line)}</span>`;
      })
      .join(
        "",
      )}</pre>${diff.truncated ? '<p class="inspect-muted">已显示前 200 行差异，完整内容可在版本预览中查看。</p>' : ""}`;
  }
  function versionLink(f, label) {
    return `<button data-space="preview" data-id="${str(f.id)}" class="version-link">${icon("file-text")}<span>${str(label)} · v${f.version || 1}<small>${bytes(f.size)}</small></span>${icon("chevron-right")}</button>`;
  }
  function versionDetail(p, view) {
    const f = view.current,
      base = view.previous,
      origin = view.origin;
    let trace = "";
    if (origin) {
      const refs = origin.inputs
        .map((i) => {
          const source = p.files.find((row) => row.id === i.file);
          return source
            ? sourceRow(
                {
                  file: source,
                  title: source.name,
                  meta: `v${source.version} · ${i.mode === "read" ? "已读取摘录" : "仅文件信息"}`,
                  glyph: "paperclip",
                },
                true,
              )
            : "";
        })
        .join("");
      trace = `<details class="version-trace"><summary>${icon("sparkles")}查看生成记录</summary><p>${str(origin.prompt)}</p><blockquote>${str(origin.result)}</blockquote>${refs}</details>`;
    }
    return `<h3>${str(f.name)}</h3><p class="version-byline">${str(origin ? "Agent 归档" : fileOrigins[f.origin] || "仓库版本")} · ${str(f.author || "项目成员")}${f.at ? " · " + str(formatStamp(f.at)) : ""}</p>
      <div class="version-pair">${base ? versionLink(base, "上一版") : ""}${versionLink(f, base ? "此版本" : "首个版本")}</div>${diffView(view.diff)}
      <details class="hash-details"><summary>内容指纹 · SHA-256</summary>${[
        base,
        f,
      ]
        .filter(Boolean)
        .map((x) => `<p>v${x.version || 1} <code>${str(x.sha256)}</code></p>`)
        .join("")}</details>${trace}`;
  }
  async function loadVersion(p, id) {
    const detail = $(".version-detail");
    if (!detail) return;
    detail.dataset.file = id;
    detail.textContent = "正在读取文件版本…";
    for (const node of dlg.querySelectorAll(".version-row"))
      node.setAttribute("aria-pressed", String(node.dataset.id === id));
    try {
      const data = await api(
        `/api/projects/${encodeURIComponent(p.event)}/changes/${encodeURIComponent(id)}?room=${encodeURIComponent(p.room)}`,
      );
      if (
        detail.isConnected &&
        detail.dataset.file === id &&
        project()?.room === p.room
      )
        detail.innerHTML = versionDetail(p, data);
    } catch (err) {
      if (detail.isConnected && detail.dataset.file === id)
        detail.textContent = err.message;
    }
  }
  function sync(p) {
    const list = $(".sources-browser");
    if (list?.dataset.room === p.room) {
      const body = list.querySelector(".all-source-list"),
        markup = sourcesList(p, $("#source-filter").value);
      if (body.dataset.snapshot !== markup) {
        body.innerHTML = markup;
        body.dataset.snapshot = markup;
      }
    }
    const review = $(".review-layout");
    if (
      review?.dataset.room === p.room &&
      Number(review.dataset.count) !== p.files.length
    ) {
      const nav = review.querySelector(".versions-list");
      if (nav) {
        nav.innerHTML = versions(p);
        const selected = review.querySelector(".version-detail").dataset.file;
        for (const node of nav.children)
          node.setAttribute(
            "aria-pressed",
            String(node.dataset.id === selected),
          );
      } else if (p.files.length) {
        showChanges(p);
      }
      review.dataset.count = p.files.length;
    }
  }
  document.addEventListener("input", (e) => {
    if (e.target.id === "source-filter" && project())
      $(".all-source-list").innerHTML = sourcesList(project(), e.target.value);
  });
  document.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-review]"),
      p = project();
    if (!b || !p) return;
    const action = b.dataset.review;
    if (action === "changes") showChanges(p, b.dataset.id);
    if (action === "version") loadVersion(p, b.dataset.id);
    if (action === "add") addSource(p);
    if (action === "sources") showSources(p);
    if (action === "collect") collectReply(p);
    if (action === "save-reply") {
      b.disabled = true;
      try {
        await post("/api/agent/" + p.event + "/" + Number(b.dataset.id), {
          room: p.room,
          action: "archive",
        });
        await refresh(true);
        if (b.isConnected && dlg.open && project()?.room === p.room) {
          const file = project().agentRuns.find(
            (r) => r.id === Number(b.dataset.id),
          )?.artifact;
          if (file) showChanges(project(), file);
          else dlg.close();
        }
      } catch (err) {
        toast(err.message);
      } finally {
        b.disabled = false;
      }
    }
    if (action === "options")
      modal(
        content(
          "项目产物",
          `<div class="inspect-options"><button class="source-row" data-review="repo">${icon("folders")}打开项目仓库</button><button class="source-row" data-review="collect">${icon("sparkles")}收录 Agent 答复</button><button class="source-row" data-review="changes">${icon("timeline")}查看版本变更</button><button class="source-row" data-review="sources">${icon("book")}查看全部来源</button></div>`,
        ),
      );
    if (action === "repo") {
      dlg.close();
      ui.studioMode = "files";
      render();
    }
  });
  document.addEventListener("submit", async (e) => {
    const form = e.target;
    if (!form.matches(".source-form")) return;
    e.preventDefault();
    const p = project(),
      button = form.querySelector("button");
    if (p?.room !== form.dataset.room || button.disabled) return;
    button.disabled = true;
    try {
      await post("/api/command", {
        ...Object.fromEntries(new FormData(form)),
        op: "source",
        event: p.event,
        room: p.room,
      });
      await refresh(true);
      if (form.isConnected && dlg.open && project()?.room === p.room)
        showSources(project());
    } catch (err) {
      form.querySelector(".form-error").textContent = err.message;
    } finally {
      button.disabled = false;
    }
  });
  return { card, sync };
})();
