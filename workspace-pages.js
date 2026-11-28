"use strict";

const weekdayNames = ["日", "一", "二", "三", "四", "五", "六"];
const agendaTypes = {
  meeting: "个人安排",
  registration: "报名截止",
  delivery: "作品提交",
};
function segmented(options, selected, action, label) {
  return `<div class="segmented" role="group" aria-label="${str(label)}">${options.map(([id, text]) => `<button data-action="${action}" data-id="${id}" aria-pressed="${selected === id}">${str(text)}</button>`).join("")}</div>`;
}
function emptyPanel(i, title, caption) {
  return `<div class="workspace-empty">${icon(i)}<strong>${str(title)}</strong>${caption ? `<p>${str(caption)}</p>` : ""}</div>`;
}
function eventOptions(selected) {
  return Object.keys(state.projects)
    .map(
      (id) =>
        `<option value="${id}" ${id === selected ? "selected" : ""}>${str(getEvent(id).name)}</option>`,
    )
    .join("");
}
function calendarEntry(row, showDate = false) {
  const event = getEvent(row.event),
    kind = row.kind || "meeting";
  return `<div class="plan-entry ${kind}"><time>${showDate ? short(row.date) : str(row.time || "全天")}</time><button data-action="detail" data-id="${row.event}"><strong>${str(row.caption || row.label || agendaTypes[kind])}</strong><small>${str(event.name)}${row.previousDay ? " · 原日期 " + str(row.previousDay) : ""}</small></button>${row.id ? ico("移除这条安排", "remove-plan", "trash", "icon", row.id) : icon("chevron-right")}</div>`;
}
function monthGrid(month, all) {
  const first = new Date(month.getFullYear(), month.getMonth(), 1, 12);
  const offset = (first.getDay() + 6) % 7;
  const total = new Date(
    month.getFullYear(),
    month.getMonth() + 1,
    0,
  ).getDate();
  const cells = [];
  for (let n = 0; n < Math.ceil((total + offset) / 7) * 7; n++) {
    const d = new Date(first);
    d.setDate(1 - offset + n);
    const date = dayKey(d),
      items = all.filter((a) => a.date === date);
    const marks = items
      .slice(0, 2)
      .map(
        (a) =>
          `<em class="${a.kind || "meeting"}">${str(a.caption || a.label)}</em>`,
      )
      .join("");
    cells.push(
      `<button class="date-cell ${d.getMonth() !== month.getMonth() ? "outside" : ""} ${date === ui.date ? "picked" : ""} ${date === today ? "today-cell" : ""}" data-action="pick-date" data-id="${date}" aria-pressed="${date === ui.date}" aria-label="${date}，${items.length} 项安排"><b>${d.getDate()}</b>${marks}${items.length > 2 ? `<small>+${items.length - 2}</small>` : ""}</button>`,
    );
  }
  return `<div class="calendar-grid">${["一", "二", "三", "四", "五", "六", "日"].map((d) => `<div class="weekday">周${d}</div>`).join("")}${cells.join("")}</div>`;
}
function calendar() {
  const m = ui.month,
    all = agenda(),
    monthKey = dayKey(m).slice(0, 7);
  const monthItems = all.filter((a) => a.date.startsWith(monthKey)),
    sel = all.filter((a) => a.date === ui.date);
  const next = all.filter((a) => a.date > ui.date).slice(0, 3),
    selected = dateOf(ui.date);
  const list =
    monthItems.map((a) => calendarEntry(a, true)).join("") ||
    emptyPanel(
      "calendar",
      "本月还没有安排",
      "选择一天，记下下一次讨论或排练。",
    );
  return (
    heading(btn("添加安排", "new-plan", "", "button dark", "plus")) +
    `<div class="planner-layout"><section class="panel month-sheet">
      <div class="sheet-toolbar"><div class="month-title"><span>${m.getFullYear()} 年</span><h2>${m.getMonth() + 1}<small>月</small></h2></div>
      <div class="planner-controls">${segmented(
        [
          ["month", "月历"],
          ["list", "清单"],
        ],
        ui.calMode,
        "cal-mode",
        "日历视图",
      )}<div class="date-controls">${ico("上个月", "prev-month", "chevron-left")}${btn("今天", "today", "", "plain-btn")}${ico("下个月", "next-month", "chevron-right")}</div></div></div>
      ${ui.calMode === "list" ? `<div class="month-list">${list}</div>` : monthGrid(m, all)}
      <div class="legend">${Object.entries(agendaTypes)
        .map(([k, v]) => `<span class="${k}">${v}</span>`)
        .join("")}</div></section>
      <aside class="planner-side"><section class="day-sheet"><div class="binding" aria-hidden="true"><i></i><i></i></div><div class="tear-date"><span>${selected.getMonth() + 1} 月 · 星期${weekdayNames[selected.getDay()]}</span><strong>${String(selected.getDate()).padStart(2, "0")}</strong><small>${ui.date === today ? "今天的安排" : "当日安排"} · ${sel.length} 项</small></div>
      <div class="day-notes">${sel.map((a) => calendarEntry(a)).join("") || '<p class="subtle">这一天还没有安排。</p>'}${btn("在这一天添加", "new-plan", "", "text-btn", "plus")}</div></section>
      <section class="panel upcoming"><div class="panel-head"><h2>接下来</h2>${icon("timeline")}</div>${next.map((a) => calendarEntry(a, true)).join("") || '<p class="subtle">后续暂无安排</p>'}</section></aside></div>`
  );
}
function teamAction(t, full = false) {
  const current = state.projects[t.event]?.team;
  if (current === t.id)
    return btn(
      "进入团队项目",
      "project",
      t.event,
      "button primary",
      "arrow-right",
    );
  if (t.have >= t.max || current)
    return `<button class="button" disabled>${t.have >= t.max ? "队伍已满" : "本场已组队"}</button>`;
  return btn(
    full ? "确认加入" : "加入队伍",
    full ? "confirm-join" : "join",
    t.id,
    "button primary",
    "plus",
  );
}
function teamCard(t) {
  const e = getEvent(t.event),
    myTeam = state.projects[t.event]?.team === t.id;
  const seats = Array.from(
    { length: t.max },
    (_, i) => `<i class="${i < t.have ? "occupied" : ""}"></i>`,
  ).join("");
  return `<article class="recruit-card ${e.art}-team"><div class="recruit-top"><span class="role-icon">${icon(e.art === "model" ? "chart-grid-dots" : e.art === "design" ? "polygon" : "code")}</span><span class="recruit-status">${myTeam ? "已加入" : t.have === t.max ? "已满员" : `空缺 ${t.max - t.have} 席`}</span></div>
    <div class="recruit-title"><h3>${str(t.title)}</h3><button data-action="detail" data-id="${t.event}">${str(e.name)} ${icon("arrow-up-right")}</button></div>
    <p>${str(t.note)}</p><div class="role-rows"><span>${icon("user")}招募角色</span><b>${str(t.role)}</b><span>${icon("clock")}合作时间</span><b>${str(t.when)}</b></div>
    <div class="seats-line"><div class="seat-dots" aria-hidden="true">${seats}</div><span>${t.have}/${t.max} 人</span></div><div class="recruit-foot">${teamAction(t)}</div></article>`;
}
function teams() {
  const seekers = state.seekers || [],
    all = state.teams,
    spot = all[0];
  const groups = {
    all,
    open: all.filter((t) => t.have < t.max && !state.projects[t.event]?.team),
    joined: all.filter((t) => state.projects[t.event]?.team === t.id),
  };
  const selected = groups[ui.teamMode];
  const invitations = (state.invites || [])
    .filter((i) => i.recipient === currentUser?.id)
    .map((i) => {
      const t = all.find((t) => t.id === i.team);
      return t
        ? `<div class="record"><div><strong>${str(t.title)} 邀请你加入</strong><span class="subtle">${str(getEvent(t.event).name)} · ${str(t.role)}</span></div><div class="actions">${teamAction(t)}${btn("婉拒", "decline", t.id, "text-btn")}</div></div>`
        : "";
    })
    .join("");
  function contact(s) {
    if (s.owner === currentUser?.id)
      return btn("撤回", "remove-seek", s.id, "button");
    const team = all.find(
      (t) =>
        t.event === s.event && t.owner === currentUser?.id && t.have < t.max,
    );
    if (!team) return "";
    return state.invites?.some(
      (i) => i.team === team.id && i.recipient === s.owner,
    )
      ? '<span class="tag">已邀请</span>'
      : btn("邀请入队", "invite", s.id, "button");
  }
  const requests = seekers
    .map(
      (s) =>
        `<div class="record"><div><strong>${str(s.author)} · ${str(s.role)}</strong><span class="subtle">${str(getEvent(s.event).name)} · ${str(s.note)}</span></div>${contact(s)}</div>`,
    )
    .join("");
  return (
    heading(
      `<div class="actions">${btn("我要找队", "seek", "", "button", "search")}${btn("发布招募", "new-team", "", "button dark", "plus")}</div>`,
    ) +
    (spot
      ? `<section class="crew-feature"><div><span>${icon("users-group")} 队伍聚焦</span><h2>${str(spot.title)}</h2><p>${str(getEvent(spot.event).name)} · ${str(spot.when)}</p>${btn("查看队伍", "team-view", spot.id, "button primary", "arrow-up-right")}</div></section>`
      : `<section class="crew-feature"><div><h2>组建参赛队伍</h2><p>发布所缺角色和合作时间，邀请同学加入项目。</p>${btn("发布第一支队伍", "new-team", "", "button primary", "plus")}</div></section>`) +
    `${invitations ? `<section class="panel request-strip"><h3>收到的组队邀请</h3>${invitations}</section>` : ""}<div class="view-heading"><h2>队伍名册 <span class="counter">${selected.length}</span></h2>${segmented(
      [
        ["all", "全部队伍"],
        ["open", "可加入"],
        ["joined", "已加入"],
      ],
      ui.teamMode,
      "team-mode",
      "队伍筛选",
    )}</div>
    <div class="recruit-grid">${selected.map(teamCard).join("") || emptyPanel("users", "这里还没有队伍", "可以切换筛选，或发布自己的招募。")}</div>
    <section class="panel request-strip"><div><span class="role-icon">${icon("user")}</span><h3>找队需求</h3></div>${requests || '<p class="subtle">填写你能承担的角色与空闲时间，让队伍找到你。</p>'}${btn("发布需求", "seek", "", "text-btn", "arrow-up-right")}</section>`
  );
}
function projectStage(t) {
  return t.done ? "done" : t.stage === "active" ? "active" : "todo";
}
const stages = { todo: "待开始", active: "进行中", done: "已完成" };
function taskBoard(p) {
  const lanes = Object.entries(stages)
    .map(([stage, label]) => {
      const tasks = p.tasks
        .map((t, i) => ({ t, i }))
        .filter(({ t }) => projectStage(t) === stage);
      const items = tasks
        .map(
          ({ t, i }) =>
            `<article class="task-note"><label><input type="checkbox" data-task="${i}" ${t.done ? "checked" : ""} aria-label="完成任务：${str(t.text)}"><span>${str(t.text)}</span></label>${btn(stage === "todo" ? "开始任务" : stage === "active" ? "移回待办" : "重新开始", "task-stage", i, "text-btn", stage === "active" ? "arrow-left" : "arrow-right")}</article>`,
        )
        .join("");
      return `<section class="lane ${stage}"><h3><i></i>${label}<small>${tasks.length}</small></h3>${items || '<p class="lane-empty">暂无任务</p>'}</section>`;
    })
    .join("");
  return `<div class="kanban">${lanes}</div><form id="add-task" class="compact-form task-compose"><input name="text" aria-label="新任务" placeholder="写下下一项任务…" maxlength="80" required><button class="button dark">${icon("plus")}添加任务</button></form>`;
}
function fileShelf(p) {
  const finalCount = p.files.filter((f) => f.final).length;
  const files = p.files
    .map(
      (f, i) =>
        `<div class="shelf-row" tabindex="-1" data-file-row="${str(f.id)}" draggable="true" data-work-file="${str(f.id)}"><span class="file-icon">${icon("file-text")}</span><div>${ProjectSpace.fileLink(f)}<small>v${f.version}${f.author ? " · " + str(f.author) : ""}${f.at ? " · " + formatStamp(f.at) : ""}</small></div>${f.final ? '<span class="final-label">最终版</span>' : btn("设为最终版", "final-file", f.id, "text-btn")}</div>`,
    )
    .join("");
  return `<div class="shelf-head"><span class="subtle">同名文件保留历史版本</span>${finalCount ? `<a class="button" href="/api/final/${p.event}" download>导出最终版 ZIP · ${finalCount}</a>` : ""}<label class="button upload-btn">${icon("upload")}上传文件<input type="file" data-upload="file" aria-label="上传项目文件"></label></div>${files || emptyPanel("folders", "文件架还是空的", "上传草稿，或在右侧讨论区发送附件。")}`;
}
function projectChat(p) {
  const messages = p.chats
    .map((c) => {
      const attachment =
        typeof c === "object" && Number.isInteger(c.file)
          ? p.files[c.file]
          : null;
      const author = typeof c === "object" && c.author ? c.author : userName();
      const text = typeof c === "string" ? c : c.text || "";
      const stamp =
        c?.at && Number.isFinite(Date.parse(c.at)) ? formatStamp(c.at) : "";
      return `<div class="message ${author === userName() ? "mine" : ""}"><span class="speaker">${str(author.slice(0, 1))}</span><div><b>${str(author)}${stamp ? `<time datetime="${str(c.at)}" title="${str(stamp)}">${str(stamp.slice(-5))}</time>` : ""}</b><p>${attachment ? icon("paperclip") + ProjectSpace.fileLink(attachment) + ` <small>v${str(attachment.version || 1)}</small>` : str(text)}</p></div></div>`;
    })
    .join("");
  const team = state.teams.find((t) => t.id === p.team);
  return `<aside class="chat-panel" data-drop="chat" aria-label="队伍聊天"><header class="chat-head"><div class="chat-title">${icon("messages")}<h2>队伍聊天</h2><span class="counter" title="消息数">${p.chats.length}</span></div>
    <div class="chat-context"><span>${str(team?.title || "个人项目")}</span><span class="chat-local"><i></i>${networkOnline ? "已连接" : "重连中"}</span></div></header>
    <div class="chat-list" tabindex="0" aria-label="团队消息">${messages || emptyPanel("messages", "发起项目讨论", "队友的消息和附件会显示在这里。")}</div>
    <form id="send-chat" class="chat-compose"><input aria-label="消息内容" name="text" placeholder="给队友发消息…" required maxlength="400"><div><label class="upload-btn icon" title="发送附件">${icon("paperclip")}<input data-upload="chat" type="file" aria-label="发送聊天附件"></label><button class="chat-send" aria-label="发送消息">${icon("send")}</button></div></form></aside>`;
}
function projectMilestones(p) {
  const upcoming = agenda()
    .filter((x) => x.event === p.event && x.date >= today)
    .slice(0, 3);
  if (!upcoming.length) return "";
  const events = upcoming
    .map((x) => {
      const delta = duration(today, x.date);
      return `<button class="milestone-ticket ${x.kind || "meeting"}" data-action="day" data-id="${x.date}"><time>${short(x.date)}</time><span><strong>${str(x.caption || x.label)}</strong><small>${delta === 0 ? "今天" : `${delta} 天后`}${x.time ? " · " + str(x.time) : ""}</small></span>${icon("arrow-up-right")}</button>`;
    })
    .join("");
  return `<section class="milestones"><div class="view-heading"><h2>项目节点</h2></div><div class="milestone-grid">${events}</div></section>`;
}
function studioLocation(p) {
  const title = p ? p.workTitle || getEvent(p.event).name : "项目推进";
  return `<div class="studio-picker">${icon("folder")}<h1 title="${str(title)}">${p ? `<button class="project-trigger" id="studio-picker" data-space="projects" aria-label="切换参赛项目" aria-haspopup="dialog">${str(title)}</button>` : str(title)}</h1>${p ? icon("chevron-down") : ""}</div>`;
}
const compactStudio = window.matchMedia("(max-width: 900px)");
compactStudio.addEventListener("change", () => {
  if (!compactStudio.matches && ["chat", "artifacts"].includes(ui.studioMode)) {
    ui.studioMode = "agent";
    if (ui.page === "studio") render();
  }
});
function studio() {
  const ids = Object.keys(state.projects);
  if (!ids.includes(ui.pid)) ui.pid = ProjectSpace.lastProject(ids);
  if (ui.pid) ProjectSpace.rememberProject(ui.pid);
  const p = state.projects[ui.pid];
  if (!p?.team && ui.studioMode === "chat") ui.studioMode = "agent";
  const mode = p ? ui.studioMode : "agent";
  const tabs = [
    ["agent", "sparkles", "Agent 对话"],
    ["tasks", "layout-kanban", "任务看板"],
    ["files", "folders", "项目仓库"],
    ["artifacts", "stack", "产物"],
    ...(p?.team ? [["chat", "messages", "队聊"]] : []),
  ];
  const toolbar = `<div class="studio-toolbar"><div class="studio-tabs" role="group" aria-label="项目视图">${tabs
    .filter(([id]) => p || id === "agent")
    .map(
      ([id, glyph, label]) =>
        `<button class="studio-tab tab-${id}" data-action="studio-mode" data-id="${id}" aria-pressed="${id === mode}">${icon(glyph)}<span>${label}</span></button>`,
    )
    .join(
      "",
    )}</div>${p ? '<button class="agent-history" data-agent="history" title="运行历史" aria-label="运行历史">' + icon("clock") + "<span>历史</span></button>" : ""}</div>`;
  let center = p ? "" : ProjectAgent.empty();
  if (p && mode === "agent") center = ProjectAgent.panel(p);
  if (p && (mode === "tasks" || mode === "files")) {
    const tasks = mode === "tasks";
    const e = getEvent(p.event);
    const summary = tasks
      ? `已完成 ${p.tasks.filter((t) => t.done).length} / ${p.tasks.length} 项 · 作品提交 ${str(deadlineLabel(e.deadlines?.delivery, day => day, "待官网公布"))}`
      : `共 ${p.files.length} 个文件版本`;
    center = `<section class="studio-resource" tabindex="0"><header class="resource-head"><div><h2>${tasks ? "任务看板" : "项目仓库"}</h2><p>${summary}</p></div>${p.team ? btn("个人草稿", "private-draft", "", "text-btn", "folder") : ""}</header>${tasks ? taskBoard(p) + projectMilestones(p) : fileShelf(p)}</section>`;
  }
  const side = p
    ? `<div class="studio-side${p.team ? " with-team" : ""}">${ProjectSpace.artifacts(p)}${p.team ? projectChat(p) : ""}</div>`
    : "";
  return `<div class="studio-desk ${p ? "" : "without-project"}" data-view="${mode}">${toolbar}<div class="studio-center">${center}</div>${side}</div>`;
}
function projectCard(p) {
  const e = getEvent(p.event);
  return `<article class="folio-card"><button class="folio-print ${e.art}" data-action="project" data-id="${p.event}" aria-label="打开${str(p.workTitle || e.name)}"><span>${e.en}</span>${icon("arrow-up-right")}</button>
  <div class="folio-copy"><span>${str(e.type)} · ${str(e.cat)}</span><h3>${str(p.workTitle || e.name)}</h3><p>${str(p.contribution || "尚未填写个人贡献")}</p>
  <div class="folio-meta"><span>${icon("folders")} ${p.files.length} 份文件</span><span>${icon("trophy")} ${p.awards.length} 项奖项</span></div>
  <div class="folio-actions">${btn("编辑作品", "edit-work", p.event, "text-btn", "file-text")}${btn("记录奖项", "award", p.event, "text-btn", "trophy")}</div></div></article>`;
}
function awardShelf(projects) {
  const proofs = projects.flatMap((p) =>
    p.awards.map(
      (a) =>
        `<article class="award-record"><span class="medal">${icon("trophy")}</span><div><h3>${str(a.title)}</h3><p>${str(p.workTitle || getEvent(p.event).name)}</p><small>本人已上传证明</small></div>${safeFile(a.file, "下载证明")}</article>`,
    ),
  );
  return `<section class="panel awards-shelf">${proofs.join("") || emptyPanel("trophy", "还没有获奖记录", "获奖后，可为参赛作品上传证书原件。")}${projects.length ? btn("为作品记录奖项", "pick-award", "", "button", "plus") : ""}</section>`;
}
function archive() {
  const projects = Object.values(state.projects),
    awards = projects.reduce((sum, p) => sum + p.awards.length, 0),
    files = projects.reduce((sum, p) => sum + p.files.length, 0);
  return (
    heading() +
    `<section class="folio-cover"><div><span class="owner-label"><i>${str(userName()[0])}</i> ${str(userName())}</span><h2>参赛作品集</h2><div class="folio-numbers"><span><b>${projects.length}</b>个项目</span><span><b>${files}</b>份文件</span><span><b>${awards}</b>项奖项</span></div></div></section>
    <div class="view-heading"><h2>${ui.archiveMode === "works" ? "我的作品" : "获奖证明"}</h2>${segmented(
      [
        ["works", "作品集"],
        ["awards", "奖项档案"],
      ],
      ui.archiveMode,
      "archive-mode",
      "作品集视图",
    )}</div>
    ${ui.archiveMode === "works" ? `<div class="folio-grid">${projects.map(projectCard).join("") || emptyPanel("folders", "还没有参赛作品", "选择一场比赛加入项目。")}</div>` : awardShelf(projects)}`
  );
}
function workspaceAction(action, id) {
  const modes = {
    "cal-mode": "calMode",
    "team-mode": "teamMode",
    "studio-mode": "studioMode",
    "archive-mode": "archiveMode",
  };
  if (modes[action]) {
    if (ui[modes[action]] === id) return true;
    ui[modes[action]] = id;
    const region = {
      "cal-mode": ".calendar-grid, .month-list",
      "team-mode": ".recruit-grid",
      "studio-mode": ".studio-resource, .agent-panel, .chat-list",
      "archive-mode": ".folio-grid, .awards-shelf",
    };
    render(region[action]);
    return true;
  }
  switch (action) {
    case "new-plan": {
      const options = eventOptions(ui.pid);
      if (!options) {
        toast("先加入一场赛事，再为项目添加安排");
        break;
      }
      modal(
        content(
          "添加项目安排",
          `<form id="plan-form" class="form-grid"><label>关联项目<select name="event" class="field">${options}</select></label><label>安排名称<input name="label" class="field" placeholder="例如，路演排练" maxlength="60" required></label><label>日期<input type="date" name="date" class="field" value="${ui.date}" required></label><label>时间<input type="time" name="time" class="field" value="19:00" required></label><button class="button primary">添加到日历</button></form>`,
        ),
      );
      break;
    }
    case "remove-plan": {
      const n = state.notes.find((n) => n.id === id);
      if (n) commit("remove-plan", { event: n.event, id });
      break;
    }
    case "team-view": {
      const t = state.teams.find((t) => t.id === id);
      if (t)
        modal(
          content(
            t.title,
            `<p class="subtle">${str(t.note)}</p><dl class="dialog-info"><dt>目标赛事</dt><dd>${str(getEvent(t.event).name)}</dd><dt>正在招募</dt><dd>${str(t.role)}</dd><dt>合作时间</dt><dd>${str(t.when)}</dd><dt>已入队</dt><dd>${t.have} / ${t.max} 人</dd></dl>${teamAction(t, true)}`,
          ),
        );
      break;
    }
    case "task-stage": {
      const p = state.projects[ui.pid];
      const t = p.tasks[Number(id)];
      if (t)
        commit("stage", {
          room: p.room,
          index: Number(id),
          stage: projectStage(t) === "active" ? "todo" : "active",
        });
      break;
    }
    case "edit-work": {
      const p = state.projects[id];
      if (!p) break;
      modal(
        content(
          "编辑作品信息",
          `<form id="work-form" class="form-grid" data-id="${id}"><label>作品名称<input class="field" name="title" value="${str(p.workTitle || getEvent(id).name)}" required maxlength="50"></label><label>我的贡献<textarea class="field" name="contribution" rows="3" placeholder="例如，我负责数据清洗、可视化和结果展示。" maxlength="200">${str(p.contribution || "")}</textarea></label><button class="button primary">保存作品信息</button></form>`,
        ),
      );
      break;
    }
    case "pick-award":
      modal(
        content(
          "为哪件作品记录奖项？",
          Object.values(state.projects)
            .map((p) =>
              btn(
                p.workTitle || getEvent(p.event).name,
                "award",
                p.event,
                "result",
                "folder",
              ),
            )
            .join(""),
        ),
      );
      break;
    default:
      return false;
  }
  return true;
}
