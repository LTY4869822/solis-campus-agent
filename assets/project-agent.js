"use strict";

const ProjectAgent = (() => {
  const drafts = new Map(),
    pending = new Set();
  let engine = "本地项目工具";
  const labels = {
    queued: "已排队",
    running: "执行中",
    ready: "已完成",
    applied: "已写入",
    dismissed: "已略过",
    cancelled: "已停止",
    failed: "运行失败",
  };
  const liveRun = (r) => r.status === "queued" || r.status === "running";
  const roomKey = (p) => (currentUser?.id || "") + "/" + p.room;
  const key = (p) => roomKey(p) + "/" + (p.agentThread || 0);
  const chatDrafts = new Map();
  const draft = (p) => {
    const id = key(p);
    if (!drafts.has(id)) drafts.set(id, { text: "", file: "", token: "" });
    return drafts.get(id);
  };
  function mark() {
    return '<span class="agent-mark" aria-hidden="true"><i></i><i></i><i></i></span>';
  }
  function starter() {
    return `<div class="agent-start">${mark()}<h2>今天想推进什么？</h2><p>和竞野 Agent 一起整理资料、规划下一步。</p></div>`;
  }
  function row(r, inHistory = false) {
    const busy = liveRun(r);
    const tasks = r.tasks || [],
      trace = r.trace || [];
    let controls = busy
      ? '<button data-agent="cancel" data-run="' + r.id + '">停止运行</button>'
      : tasks.length && r.status === "ready"
        ? '<button class="apply" data-agent="apply" data-run="' +
          r.id +
          '">加入看板 · ' +
          tasks.length +
          '</button><button data-agent="dismiss" data-run="' +
          r.id +
          '">略过</button>'
        : "";
    if (inHistory && r.artifact)
      controls +=
        '<a href="/api/files/' +
        str(r.artifact) +
        '" download>下载已归档答复</a>';
    return (
      `<article class="agent-turn"><div class="agent-question"><small>${str(r.author)} · ${str(formatStamp(r.created))}</small><p>${str(r.prompt)}</p></div>
       <div class="agent-reply"><div class="agent-receipt" ${["ready", "applied", "dismissed"].includes(r.status) && !inHistory ? 'draggable="true" data-run-file="' + r.id + '" title="可将答复拖入产物区，保存为 Markdown"' : ""}>${icon("sparkles")}<strong>竞野 Agent</strong><span class="run-label ${busy ? "busy" : ""}">${str(labels[r.status] || r.status)}</span></div>` +
      (r.result
        ? '<p class="agent-text">' +
          str(r.result).replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>") +
          "</p>"
        : "") +
      trace.filter((s) => s.file && s.mode === "read").map((s) =>
        `<a class="agent-citation" href="/api/files/${encodeURIComponent(s.file)}/view" target="_blank" rel="noopener noreferrer">查看依据 · ${str(s.detail)} ↗</a>`
      ).join("") +
      (inHistory && trace.length
        ? '<details class="agent-trace" data-trace="' +
          r.id +
          '"><summary>执行记录 · ' +
          trace.length +
          " 步</summary>" +
          trace
            .map(
              (s) =>
                "<div><b>" +
                str(s.tool) +
                "</b><span>" +
                str(s.detail) +
                "</span></div>",
            )
            .join("") +
          "</details>"
        : "") +
      (tasks.length
        ? '<div class="agent-proposals"><b>任务建议</b><ul>' +
          tasks.map((t) => "<li>" + str(t) + "</li>").join("") +
          "</ul></div>"
        : "") +
      (controls ? '<div class="agent-decisions">' + controls + "</div>" : "") +
      (r.decision
        ? '<small class="agent-signed">' + str(r.decision) + "</small>"
        : "") +
      "</div></article>"
    );
  }
  function feed(p) {
    const runs = p.agentRuns || [];
    return runs.length
      ? runs
          .slice()
          .reverse()
          .map((r) => row(r))
          .join("")
      : starter();
  }
  function panel(p) {
    const d = draft(p),
      files = p.files;
    const active = (p.agentRuns || []).some(liveRun) || pending.has(key(p));
    return (
      '<section class="agent-panel" data-agent-room="' +
      str(p.room) +
      '" data-thread="' +
      (p.agentThread || 0) +
      '" aria-label="竞野 Agent">' +
      ProjectSpace.threadBar(p) +
      '<div class="agent-stream"><div class="agent-feed" tabindex="0" aria-label="项目 Agent 对话">' +
      feed(p) +
      '</div><button type="button" class="agent-latest" data-agent="latest" aria-label="回到最新消息" title="回到最新消息" hidden>' +
      icon("arrow-down") +
      '</button></div><form id="agent-compose" data-drop="agent"><label class="agent-input-label" for="agent-prompt">给项目 Agent 的消息</label><textarea id="agent-prompt" maxlength="1200" rows="2" placeholder="和竞野 Agent 一起推进项目…" required>' +
      str(d.text) +
      "</textarea>" +
      '<div class="agent-tools"><label title="选择要引用的项目资料">' +
      icon("paperclip") +
      '<select id="agent-file" aria-label="引用项目资料"><option value="">引用项目资料</option>' +
      files
        .map(
          (f) =>
            '<option value="' +
            str(f.id) +
            '" ' +
            (d.file === f.id ? "selected" : "") +
            ">" +
            str(f.name) +
            " · v" +
            f.version +
            "</option>",
        )
        .join("") +
      '</select></label><small class="agent-engine">' +
      icon("circle-dot") +
      str(engine) +
      "</small>" +
      '<button type="submit" class="agent-send" aria-label="发送给 Agent" title="Enter 发送，Shift+Enter 换行" ' +
      (active ? "disabled" : "") +
      ">" +
      icon("arrow-down") +
      '<span class="agent-input-label">' +
      (active ? "运行中" : "发送") +
      "</span></button></div></form></section>"
    );
  }
  function empty() {
    return `<section class="agent-panel agent-welcome"><div class="agent-start">${mark()}<h2>从一个参赛项目开始</h2><p>把赛事加入参赛计划，即可在这里和 Agent 及队友一起工作。</p><div class="welcome-actions"><a class="welcome-link" href="#overview">选择赛事 ${icon("arrow-right")}</a>${currentUser ? "" : '<button data-action="login">登录工作区</button>'}</div></div></section>`;
  }
  function capture() {
    const box = document.querySelector(".agent-panel[data-agent-room]"),
      el = box?.querySelector(".agent-feed");
    return el
      ? {
          room: box.dataset.agentRoom,
          thread: box.dataset.thread,
          top: el.scrollTop,
          tail: el.scrollHeight - el.scrollTop - el.clientHeight < 40,
        }
      : null;
  }
  function restore(before) {
    const box = document.querySelector(".agent-panel[data-agent-room]"),
      el = box?.querySelector(".agent-feed");
    if (!el) return;
    if (
      before?.room === box.dataset.agentRoom &&
      before.thread === box.dataset.thread
    ) {
      el.scrollTop = before.tail ? el.scrollHeight : before.top;
    } else el.scrollTop = el.scrollHeight;
    updateLatest(el);
  }
  function updateLatest(feed) {
    feed.nextElementSibling.hidden =
      feed.scrollHeight - feed.scrollTop - feed.clientHeight < 60;
  }
  document.addEventListener(
    "scroll",
    (e) => {
      if (e.target.matches?.(".agent-feed")) updateLatest(e.target);
    },
    true,
  );
  function sync(p) {
    const box = document.querySelector(".agent-panel[data-agent-room]");
    if (
      !box ||
      box.dataset.agentRoom !== p?.room ||
      Number(box.dataset.thread) !== p.agentThread
    )
      return;
    const before = capture(),
      target = box.querySelector(".agent-feed");
    const next = JSON.stringify(p.agentRuns || []);
    if (target.dataset.snapshot !== next) {
      target.innerHTML = feed(p);
      target.dataset.snapshot = next;
      restore(before);
    }
    const send = box.querySelector(".agent-send"),
      busy = (p.agentRuns || []).some(liveRun) || pending.has(key(p));
    const title =
      p.agentThreads.find((t) => t.id === p.agentThread)?.title || "新对话";
    box.querySelector(".thread-current span").textContent = title;
    send.disabled = busy;
    send.querySelector("span").textContent = busy ? "运行中" : "发送";
  }
  function current() {
    return ui.page === "studio" ? state.projects[ui.pid] : null;
  }
  async function send(prompt) {
    const p = current();
    if (!p || !prompt.trim() || pending.has(key(p))) return;
    if ((p.agentRuns || []).some(liveRun)) return toast("请等待当前运行完成");
    const d = draft(p);
    const file = d.file;
    const command = prompt.trim().replace(/[。！!？?]+$/, "");
    let intent = "ask";
    if (!file && ["进度简报", "生成当前项目的进度简报"].includes(command))
      intent = "summary";
    if (!file && ["交付检查", "检查交付材料和时间节点"].includes(command))
      intent = "delivery";
    const sig = JSON.stringify([intent, prompt, file]);
    if (d.signature !== sig) {
      d.signature = sig;
      d.token =
        crypto.randomUUID?.() ||
        Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-");
    }
    const token = d.token;
    pending.add(key(p));
    sync(p);
    try {
      await post("/api/agent/" + p.event, {
        room: p.room,
        thread: p.agentThread || 0,
        token,
        intent,
        prompt,
        file,
      });
      if (d.text.trim() === prompt.trim()) {
        d.text = "";
        d.file = "";
        if (
          current()?.room === p.room &&
          current().agentThread === p.agentThread &&
          $("#agent-prompt")
        ) {
          $("#agent-prompt").value = "";
          $("#agent-file").value = "";
        }
      }
      if (d.token === token) d.signature = "";
      await refresh();
    } catch (err) {
      toast(err.message);
    } finally {
      pending.delete(key(p));
      if (current()) sync(current());
    }
  }
  async function showHistory(p, before) {
    const params = new URLSearchParams({
      room: p.room,
      thread: p.agentThread || 0,
    });
    if (before) params.set("before", before);
    const rows = await api("/api/agent/" + p.event + "?" + params);
    if (current()?.room !== p.room || current().agentThread !== p.agentThread)
      return;
    const html =
      rows.map((r) => row(r, true)).join("") ||
      '<p class="subtle">暂无更多运行记录。</p>';
    const more =
      rows.length === 20
        ? '<button class="button" data-agent="older" data-run="' +
          rows.at(-1).id +
          '">更早记录</button>'
        : "";
    if (before) {
      const target = $("#agent-older");
      if (target)
        target.outerHTML = html + '<div id="agent-older">' + more + "</div>";
    } else
      modal(
        content(
          "项目运行历史",
          html + '<div id="agent-older">' + more + "</div>",
        ),
      );
  }
  document.addEventListener("input", (e) => {
    const p = current();
    if (!p) return;
    if (e.target.id === "agent-prompt") draft(p).text = e.target.value;
    if (e.target.matches("#send-chat input[name=text]"))
      chatDrafts.set(roomKey(p), e.target.value);
  });
  document.addEventListener("change", (e) => {
    const p = current();
    if (p && e.target.id === "agent-file") draft(p).file = e.target.value;
  });
  document.addEventListener("submit", (e) => {
    if (e.target.id !== "agent-compose") return;
    e.preventDefault();
    e.stopImmediatePropagation();
    const p = current();
    if (p) send(draft(p).text);
  });
  document.addEventListener("keydown", (e) => {
    if (
      e.target.id === "agent-prompt" &&
      e.key === "Enter" &&
      !e.shiftKey &&
      e.keyCode !== 229 &&
      !e.isComposing
    ) {
      e.preventDefault();
      e.target.form.requestSubmit();
    }
  });
  document.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-agent]");
    if (!b) return;
    const p = current();
    if (!p) return;
    const a = b.dataset.agent;
    if (a === "latest") {
      const feed = $(".agent-feed");
      feed.scrollTop = feed.scrollHeight;
      feed.focus({ preventScroll: true });
      return;
    }
    try {
      if (a === "history" || a === "older") {
        await showHistory(p, a === "older" ? b.dataset.run : null);
        return;
      }
      b.disabled = true;
      await post("/api/agent/" + p.event + "/" + b.dataset.run, {
        room: p.room,
        action: a,
      });
      await refresh();
      if (dlg.open && $("#agent-older")) await showHistory(p);
    } catch (err) {
      toast(err.message);
    } finally {
      if (b.isConnected) b.disabled = false;
    }
  });
  return {
    panel,
    empty,
    sync,
    capture,
    restore,
    attach(p, id) {
      draft(p).file = id;
      if (
        current()?.room === p.room &&
        current().agentThread === p.agentThread
      ) {
        ui.studioMode = "agent";
        render();
        $("#agent-prompt")?.focus();
      }
    },
    chatText(p) {
      return chatDrafts.get(roomKey(p)) || "";
    },
    clearChat(p, text) {
      if (p && chatDrafts.get(roomKey(p)) === text) {
        chatDrafts.delete(roomKey(p));
        if (current()?.room === p.room) {
          const input = $("#send-chat input[name=text]");
          if (input && input.value === text) input.value = "";
        }
      }
    },
    engine(value) {
      engine = value || "本地项目工具";
    },
    logout() {
      drafts.clear();
      chatDrafts.clear();
    },
  };
})();
