"use strict";

const ProjectSpace = (() => {
  const dragType = "application/x-fieldwork-item";
  const newThreadTokens = new Map();
  const localHost = ["localhost", "127.0.0.1", "[::1]"].includes(
    location.hostname,
  );
  const activeProject = () =>
    ui.page === "studio" ? state.projects[ui.pid] : null;
  const teamTitle = (p) =>
    state.teams.find((t) => t.id === p.team)?.title || "个人项目";
  const prefKey = () => "fieldwork.project." + (currentUser?.id || "guest");
  function lastProject(ids) {
    let saved;
    try {
      saved = localStorage.getItem(prefKey());
    } catch {}
    return ids.includes(saved) ? saved : ids[0] || "";
  }
  function rememberProject(id) {
    try {
      if (localStorage.getItem(prefKey()) !== id)
        localStorage.setItem(prefKey(), id);
    } catch {}
  }
  function projectRows(value) {
    const terms = value.trim().toLocaleLowerCase().split(/\s+/);
    const rows = Object.values(state.projects).filter((p) => {
      const e = getEvent(p.event);
      const text = [e.name, e.alias, p.workTitle, teamTitle(p)]
        .join(" ")
        .toLocaleLowerCase();
      return terms.every((term) => text.includes(term));
    });
    // Keep the current workspace in sight when a long list first opens.
    rows.sort(
      (a, b) => Number(b.event === ui.pid) - Number(a.event === ui.pid),
    );
    return (
      rows
        .map((p) => {
          const name = getEvent(p.event).name;
          return `<button class="picker-row" data-space="select-project" data-id="${str(p.event)}" aria-current="${p.event === ui.pid}"><span class="picker-glyph">${icon(p.team ? "users-group" : "folder")}</span><span class="picker-copy"><strong>${str(p.workTitle || name)}</strong><small>${str(teamTitle(p))}${p.workTitle && p.workTitle !== name ? " · " + str(name) : ""}</small></span>${p.event === ui.pid ? icon("check") : ""}</button>`;
        })
        .join("") || '<p class="picker-empty">没有找到匹配的项目</p>'
    );
  }
  function showProjects() {
    modal(
      content(
        "切换参赛项目",
        `<label class="picker-search">${icon("search")}<input id="project-query" autocomplete="off" aria-label="搜索参赛项目" placeholder="搜索赛事、作品或队伍"></label><div class="picker-list" id="project-results">${projectRows("")}</div>`,
      ),
    );
    $("#project-query").focus();
  }
  document.addEventListener("input", (e) => {
    if (e.target.id === "project-query")
      $("#project-results").innerHTML = projectRows(e.target.value);
  });
  document.addEventListener("keydown", (e) => {
    if (e.isComposing || !dlg.open || !$("#project-results")) return;
    const rows = [...dlg.querySelectorAll(".picker-row")];
    if (!rows.length) return;
    if (e.key === "Enter" && e.target.id === "project-query") {
      e.preventDefault();
      rows[0].click();
    }
    if (["ArrowDown", "ArrowUp"].includes(e.key)) {
      e.preventDefault();
      const i = rows.indexOf(e.target);
      rows[
        i === -1 && e.key === "ArrowUp"
          ? rows.length - 1
          : (i + (e.key === "ArrowDown" ? 1 : -1) + rows.length) % rows.length
      ].focus();
    }
  });
  function threadBar(p) {
    const thread = p.agentThreads?.find((t) => t.id === p.agentThread);
    return `<div class="thread-bar"><button data-space="threads" class="thread-current" aria-haspopup="dialog" title="切换项目对话">${icon("messages")}<span>${str(thread?.title || "新对话")}</span>${icon("chevron-down")}</button><button data-space="new-thread" class="thread-new">${icon("plus")}新建聊天</button></div>`;
  }
  function showThreads(p) {
    const rows = (p.agentThreads || [])
      .map(
        (t) =>
          `<button class="picker-row" data-space="select-thread" data-id="${t.id}" aria-current="${t.id === p.agentThread}"><span class="picker-glyph">${icon("messages")}</span><span class="picker-copy"><strong>${str(t.title || "新对话")}</strong>${t.created ? "<small>" + str(formatStamp(t.created)) + "</small>" : ""}</span>${t.id === p.agentThread ? icon("check") : ""}</button>`,
      )
      .join("");
    modal(
      content(
        "项目对话",
        `<div class="thread-dialog-actions"><button class="button" data-space="new-thread">${icon("plus")}新建聊天</button></div><div class="picker-list">${rows}</div>`,
      ),
    );
  }
  function fileLink(f) {
    return `<a href="/api/files/${str(f.id)}/view" target="_blank" rel="noopener" draggable="true" data-work-file="${str(f.id)}" data-space="preview" data-id="${str(f.id)}">${str(f.name)}</a>`;
  }
  function artifactRows(p) {
    const files = p.files.filter((f) => f.artifact !== false).reverse();
    const rows = files
      .map(
        (f) =>
          `<button class="artifact-row" data-space="preview" data-id="${str(f.id)}" draggable="true" data-work-file="${str(f.id)}"><span class="artifact-glyph">${icon("file-text")}</span><span class="picker-copy"><strong>${str(f.name)}</strong><small>v${f.version || 1} · ${str(f.author || "项目成员")}</small></span>${icon("chevron-right")}</button>`,
      )
      .join("");
    return (
      ArtifactInspector.card(p) +
      `<div class="artifacts-caption">产物文件 <small>${files.length}</small></div>` +
      (rows ||
        `<p class="artifact-drop-hint">${icon("upload")}拖入文件或 Agent 答复</p>`)
    );
  }
  function artifacts(p) {
    return `<section class="artifact-panel" data-drop="artifacts" aria-label="项目产物"><header class="artifact-head"><h2>${icon("stack")}项目产物</h2><label class="artifact-add upload-btn" title="上传产物">${icon("plus")}<input type="file" multiple data-artifact-upload aria-label="上传产物"></label></header><div class="artifact-list" tabindex="0">${artifactRows(p)}</div></section>`;
  }
  function syncArtifacts(p) {
    ArtifactInspector.sync(p);
    const list = $(".artifact-list");
    if (list) {
      const rows = artifactRows(p);
      if (list.dataset.snapshot !== rows) {
        const top = list.scrollTop;
        list.innerHTML = rows;
        list.dataset.snapshot = rows;
        list.scrollTop = top;
      }
    }
    const select = $("#agent-file");
    if (select && select.options.length !== p.files.length + 1) {
      const selected = select.value;
      select.replaceChildren(
        new Option("引用项目资料", ""),
        ...p.files.map((f) => new Option(f.name + " · v" + f.version, f.id)),
      );
      select.value = selected;
    }
  }
  function showFile(p, f) {
    const src = "/api/files/" + encodeURIComponent(f.id);
    const action = (id, label, glyph) =>
      `<button data-space="${id}" data-id="${str(f.id)}" class="viewer-action">${icon(glyph)}${label}</button>`;
    modal(
      content(
        f.name,
        `<div class="file-viewer" data-view-file="${str(f.id)}"><div class="viewer-meta"><span>${icon("folders")}${str(p.workTitle || getEvent(p.event).name)} / 项目仓库</span><small>v${f.version || 1} · ${str(f.author || "项目成员")}</small></div>
      <div class="viewer-tools">${action("expand", "放大预览", "chevrons-up")}<button class="viewer-action" data-review="changes" data-id="${str(f.id)}">${icon("timeline")}版本变更</button><a class="viewer-action" href="${src}/view" target="_blank" rel="noopener noreferrer">${icon("arrow-up-right")}浏览器打开</a>${action("locate", "仓库中定位", "folder")}${localHost ? action("reveal", "系统文件夹", "folders") : ""}<a class="viewer-action" href="${src}" download>${icon("file-download")}下载</a></div>
      <iframe class="file-frame" src="${src}/view" title="${str(f.name)}预览"></iframe><div class="viewer-footer">${action("attach", "引用到 Agent", "paperclip")}${f.artifact === false ? action("pin", "加入产物区", "stack") : ""}${p.team ? action("share", "发送到队聊", "send") : ""}</div><small class="local-file-path" role="status"></small></div>`,
      ),
    );
  }
  async function command(p, op, extra) {
    return post("/api/command", { event: p.event, room: p.room, op, ...extra });
  }
  async function upload(p, target, files) {
    if (target === "agent" && files.length !== 1)
      throw new Error("每条 Agent 消息可引用一个文件。");
    let saved;
    try {
      for (const f of files) {
        saved = await command(p, "file", {
          ...(await uploadPayload(f)),
          chat: target === "chat",
        });
      }
    } finally {
      await refresh(true);
    }
    if (target === "agent" && saved) ProjectAgent.attach(p, saved.file);
    if (saved)
      toast(
        target === "chat"
          ? "附件已发送"
          : target === "agent"
            ? "已引用文件"
            : "已加入产物区",
      );
  }
  async function reuse(p, target, f) {
    if (target === "agent") {
      ProjectAgent.attach(p, f.id);
      return;
    }
    if (target === "artifacts" && f.artifact !== false) {
      toast("此文件已在产物区");
      return;
    }
    await command(p, target === "artifacts" ? "pin-file" : "share-file", {
      id: f.id,
    });
    await refresh(true);
    toast(target === "artifacts" ? "已加入产物区" : "附件已发送");
  }
  document.addEventListener("change", async (e) => {
    if (!e.target.matches("[data-artifact-upload]")) return;
    const p = activeProject(),
      files = [...e.target.files];
    if (!p || !files.length) return;
    try {
      await upload(p, "artifacts", files);
    } catch (err) {
      toast(err.message);
    }
  });
  document.addEventListener("click", async (e) => {
    const button = e.target.closest("[data-space]");
    if (!button) return;
    const p = activeProject();
    if (!p) return;
    e.preventDefault();
    const action = button.dataset.space,
      id = button.dataset.id;
    const file = p.files.find((f) => f.id === id);
    try {
      if (action === "projects") return showProjects();
      if (action === "select-project") {
        if (!state.projects[id]) return;
        ui.pid = id;
        ui.studioMode = "agent";
        dlg.close();
        render();
        $("#studio-picker")?.focus();
        return;
      }
      if (action === "threads") return showThreads(p);
      if (action === "new-thread" || action === "select-thread") {
        button.disabled = true;
        const key = currentUser.id + "/" + p.room;
        if (action === "new-thread" && !newThreadTokens.has(key))
          newThreadTokens.set(
            key,
            Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-"),
          );
        await post("/api/agent/" + p.event + "/threads", {
          room: p.room,
          action: action === "new-thread" ? "new" : "select",
          thread: Number(id) || 0,
          token: newThreadTokens.get(key),
        });
        await refresh(true);
        if (action === "new-thread") newThreadTokens.delete(key);
        if (activeProject()?.room === p.room) {
          dlg.close();
          ui.studioMode = "agent";
          render();
          $("#agent-prompt")?.focus();
        }
        return;
      }
      if (!file) return;
      if (action === "preview") return showFile(p, file);
      if (action === "expand") {
        const expanded = dlg.classList.toggle("file-expanded");
        button.setAttribute("aria-pressed", String(expanded));
        button.innerHTML =
          icon("chevrons-up") + (expanded ? "还原大小" : "放大预览");
        return;
      }
      if (action === "locate") {
        dlg.close();
        ui.studioMode = "files";
        render();
        const row = document.querySelector(
          '[data-file-row="' + CSS.escape(file.id) + '"]',
        );
        if (row) {
          row.scrollIntoView({ block: "center" });
          row.focus({ preventScroll: true });
        }
        return;
      }
      if (action === "reveal") {
        const result = await post("/api/files/" + file.id + "/reveal", {});
        if ($(".file-viewer")?.dataset.viewFile === file.id)
          $(".local-file-path").textContent = result.path;
        return;
      }
      if (["pin", "share", "attach"].includes(action)) {
        button.disabled = true;
        await reuse(
          p,
          { pin: "artifacts", share: "chat", attach: "agent" }[action],
          file,
        );
        dlg.close();
      }
    } catch (err) {
      toast(err.message);
    } finally {
      if (button.isConnected) button.disabled = false;
    }
  });
  document.addEventListener(
    "close",
    (e) => {
      if (e.target.id === "dialog") e.target.classList.remove("file-expanded");
    },
    true,
  );

  document.addEventListener("dragstart", (e) => {
    const item = e.target.closest("[data-work-file],[data-run-file]");
    const p = activeProject();
    if (!item || !p) return;
    e.dataTransfer.setData(
      dragType,
      JSON.stringify({
        room: p.room,
        id: item.dataset.workFile,
        run: item.dataset.runFile,
      }),
    );
    e.dataTransfer.effectAllowed = "copy";
  });
  const accepts = (dt) =>
    dt &&
    Array.from(dt.types).some((type) => type === dragType || type === "Files");
  const clearDrop = () =>
    document
      .querySelectorAll(".is-drop-target")
      .forEach((n) => n.classList.remove("is-drop-target"));
  document.addEventListener("dragover", (e) => {
    const target = e.target.closest("[data-drop]");
    if (!target || !accepts(e.dataTransfer)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
    if (!target.classList.contains("is-drop-target")) {
      clearDrop();
      target.classList.add("is-drop-target");
    }
  });
  document.addEventListener("dragleave", (e) => {
    const target = e.target.closest("[data-drop]");
    if (
      target &&
      (!(e.relatedTarget instanceof Node) || !target.contains(e.relatedTarget))
    )
      target.classList.remove("is-drop-target");
  });
  document.addEventListener("dragend", clearDrop);
  document.addEventListener("drop", async (e) => {
    clearDrop();
    const p = activeProject(),
      target = e.target.closest("[data-drop]")?.dataset.drop;
    if (!p || !target || !accepts(e.dataTransfer)) return;
    e.preventDefault();
    try {
      const raw = e.dataTransfer.getData(dragType);
      if (!raw) {
        await upload(p, target, [...e.dataTransfer.files]);
        return;
      }
      const ref = JSON.parse(raw);
      if (ref.room !== p.room) throw new Error("请选择当前项目的文件。");
      if (ref.run) {
        if (target !== "artifacts")
          throw new Error("将答复拖入产物区即可保存。");
        await post("/api/agent/" + p.event + "/" + Number(ref.run), {
          room: p.room,
          action: "archive",
        });
        await refresh(true);
        toast("答复已保存为 Markdown 产物");
        return;
      }
      const file = p.files.find((f) => f.id === ref.id);
      if (!file) throw new Error("此项目中找不到该文件。");
      await reuse(p, target, file);
    } catch (err) {
      toast(err.message);
    }
  });
  return {
    lastProject,
    rememberProject,
    threadBar,
    fileLink,
    artifacts,
    syncArtifacts,
  };
})();
