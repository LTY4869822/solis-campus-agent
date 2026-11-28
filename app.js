"use strict";
const $ = (s, root = document) => root.querySelector(s);
const str = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const icon = (name) =>
  `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${window.fieldIcons[name] || ""}</svg>`;
const pages = {
  overview: ["竞赛总览", "compass"],
  calendar: ["竞赛日历", "calendar-event"],
  teams: ["组队大厅", "users-group"],
  studio: ["项目推进", "layout-kanban"],
  archive: ["我的项目", "folders"],
};
let today = "",
  events = [],
  state = emptyState();
const getEvent = (id) => events.find((e) => e.id === id);
const cats = [
  "全部赛事",
  "学科竞赛",
  "黑客松",
  "企业挑战",
  "创意设计",
  "高校竞赛目录",
];
const status = verifiedStatus;
const short = (s) => (s ? s.slice(5).replace("-", ".") : "待公布");
const badge = (e) =>
  `<span class="badge ${status(e) === "报名中" ? "" : status(e) === "即将开放" ? "soon" : "closed"}">${status(e)}</span>`;
const dateOf = (s) => new Date(s + "T12:00:00");
function dayKey(d) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
const duration = (a, b) => Math.round((dateOf(b) - dateOf(a)) / 86400000);

const ui = {
  page: "overview",
  cat: cats[0],
  filter: "全部状态",
  savedOnly: false,
  list: false,
  shown: 12,
  slide: 0,
  date: "",
  month: new Date(),
  pid: "",
  calMode: "month",
  teamMode: "all",
  studioMode: "agent",
  archiveMode: "works",
};
const main = $("#main"),
  dlg = $("#dialog"),
  body = $("#dialog-body");
let toastTimer;
function toast(msg, kind = "") {
  const el = $("#toast");
  el.textContent = msg;
  el.dataset.kind = kind;
  if (kind === "award")
    el.insertAdjacentHTML(
      "afterbegin",
      `<span class="award-glint" aria-hidden="true">${icon("trophy")}</span>`,
    );
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 2300);
}

function nav() {
  return Object.entries(pages)
    .map(
      ([id, [label, i]], n) =>
        `${n === 0 ? '<div class="nav-label">探索</div>' : n === 3 ? '<div class="nav-label spaced">项目空间</div>' : ""}<a href="#${id}" class="nav-item ${ui.page === id ? "active" : ""}" ${ui.page === id ? 'aria-current="page"' : ""}>${icon(i)}${label}</a>`,
    )
    .join("");
}
function heading(extra = "") {
  return `<div class="page-title"><h1>${pages[ui.page][0]}</h1>${extra || `<span class="today">${icon("calendar-event")}${str(today)}<span>·</span>星期${weekdayNames[dateOf(today).getDay()]}</span>`}</div>`;
}
function btn(label, action, id = "", style = "button", i = "") {
  return `<button class="${style}" data-action="${action}" data-id="${str(id)}">${i ? icon(i) : ""}${str(label)}</button>`;
}
function ico(label, action, i, cls = "icon", id = "") {
  return `<button class="${cls}" data-action="${action}" data-id="${str(id)}" title="${str(label)}" aria-label="${str(label)}">${icon(i)}</button>`;
}
function hero() {
  const features = events.slice(0, 3),
    e = features[ui.slide % features.length];
  if (!e) return "";
  const previews = features
    .map(
      (item, i) =>
        `<button class="slide-preview" data-action="slide" data-id="${i}" aria-label="切换到${str(item.name)}" aria-pressed="${i === ui.slide}" title="${str(item.name)}"><i class="${item.art}" aria-hidden="true"></i></button>`,
    )
    .join("");
  return `<article class="hero" aria-label="精选赛事"><div class="hero-scene" aria-hidden="true"><div class="hero-art ${e.art}"></div><div class="hero-light"></div></div>
    <div class="hero-body"><span class="eyeline">${icon("compass")}${str(e.cat)}</span><h2>${str(e.name)}</h2>
    <div class="hero-meta"><span>${icon("calendar-event")}${registrationLabel(e, day => short(day) + " 报名截止", "报名时间待确认")}</span><span>${str(e.type)}</span></div>
    <button class="hero-cta" data-action="detail" data-id="${e.id}">查看赛事${icon("arrow-up-right")}</button></div>
    <div class="hero-pages" role="group" aria-label="切换精选赛事">${ico("上一场精选", "prev-slide", "chevron-left", "slide-arrow")}${previews}${ico("下一场精选", "next-slide", "chevron-right", "slide-arrow")}</div></article>`;
}
function agenda() {
  const items = [...state.notes];
  for (const [id] of Object.entries(state.projects)) {
    const e = getEvent(id);
    if (!e) continue;
    for (const [key, deadline] of Object.entries(e.deadlines || {})) {
      if (!deadline) continue;
      const note = deadlineReview(deadline) ? " · 待复核" : deadline.previous ? " · 日期已更新" : "";
      const kind = key.startsWith("registration-") ? "registration" : key;
      const title = deadlineTitle(kind, deadline);
      items.push({event:id, kind, date:deadline.day, time:deadline.instant?.slice(11,16) || "",
                  previousDay:deadline.previous?.day, caption:title + note, label:e.name + " · " + title + note});
    }
  }
  return items
    .filter((item) => item.date)
    .sort((a, b) => (a.date + a.time).localeCompare(b.date + b.time));
}
function agendaLine(n) {
  return `<button class="agenda-line" data-action="detail" data-id="${n.event}"><i></i><span><strong>${str(n.label)}</strong><small>${short(n.date)}${n.time ? " · " + n.time : ""}</small></span>${icon("chevron-right")}</button>`;
}
function schedule() {
  const d = dateOf(today);
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7));
  const days = Array.from({ length: 7 }, (_, i) => {
    const x = new Date(d);
    x.setDate(x.getDate() + i);
    return dayKey(x);
  });
  return `<aside class="schedule"><div class="panel-head"><h2>本周日程</h2>${ico("打开竞赛日历", "calendar", "arrow-up-right")}</div><div class="week">${days.map((k) => `<button class="day-mini ${k === today ? "current" : ""}" data-action="day" data-id="${k}"><small>${weekdayNames[dateOf(k).getDay()]}</small><b>${Number(k.slice(8))}</b></button>`).join("")}</div><div class="agenda">${
    agenda()
      .filter((n) => n.date >= days[0] && n.date <= days[6])
      .slice(0, 2)
      .map(agendaLine)
      .join("") ||
    `<div class="week-empty">${icon("calendar-event")}<span>${currentUser ? "本周暂无项目安排" : "登录后查看个人赛程"}</span>${btn(currentUser ? "打开日历" : "登录", "" + (currentUser ? "calendar" : "login"), "", "text-btn", "arrow-right")}</div>`
  }</div></aside>`;
}
function card(e) {
  const saved = state.saved.includes(e.id);
  return `<article class="card"><button class="poster ${e.art}" data-action="detail" data-id="${e.id}" aria-label="查看${str(e.name)}"><span class="poster-word" lang="en">${e.en}</span></button>${ico(saved ? "取消收藏" : "收藏赛事", "save", "bookmark", "save" + (saved ? " saved" : ""), e.id)}<div class="card-copy"><div class="card-meta">${badge(e)}<span class="kind">${e.cat}</span></div>${btn(e.name, "detail", e.id, "card-name")}<div class="meta">${icon("users")}${e.type}<span>·</span>${str(officialLabel(e))}</div><div class="footline"><span class="meta">${icon("calendar-event")}报名截止</span><b>${registrationLabel(e, day => day.replaceAll("-", "."), "待核实")}</b></div></div></article>`;
}
function catalog() {
  const found = events.filter(
    (e) =>
      (ui.cat === cats[0] ||
        ui.cat === e.cat ||
        (ui.cat === "高校竞赛目录" && e.directoryNo)) &&
      (!ui.savedOnly || state.saved.includes(e.id)) &&
      (ui.filter === "全部状态" || ui.filter === status(e)),
  );
  return `<section class="catalog" id="catalog"><div class="section-head"><h2>${ui.savedOnly ? "我的收藏" : "赛事目录"}<span class="counter">${found.length}</span></h2><div class="actions">${ui.savedOnly ? btn("查看全部", "clear-saved", "", "selectlike") : ""}${btn(ui.filter === "全部状态" ? "筛选" : ui.filter, "filters", "", "selectlike", "adjustments-horizontal")}<div class="view-switch">${ico("卡片视图", "grid", "layout-grid", ui.list ? "" : "selected")}${ico("列表视图", "list", "list", ui.list ? "selected" : "")}</div></div></div><div class="filters">${cats.map((c) => btn(c, "cat", c, `filter ${c === ui.cat ? "on" : ""}`)).join("")}</div>${found.length ? `<div class="cards ${ui.list ? "as-list" : ""}">${found.slice(0, ui.shown).map(card).join("")}</div>${found.length > ui.shown ? `<div class="catalog-more">${btn("显示更多赛事", "more", "", "button", "plus")}<small>已显示 ${ui.shown} / ${found.length} 项</small></div>` : ""}` : '<p class="empty panel">当前条件下没有赛事。</p>'}</section>`;
}
function overview() {
  return (
    heading() +
    `<div class="feature-grid">${hero()}${schedule()}</div>` +
    monitorBar() +
    catalog()
  );
}
function safeFile(f, label) {
  if (!f || !/^\/api\/files\/[a-f0-9]{32}$/.test(f.url)) return "";
  return `<a href="${str(f.url)}" download="${str(f.name)}">${str(label || f.name)}</a>`;
}
let studioLocationHtml = "";
function render(region = "") {
  const agentScroll = ProjectAgent.capture();
  const artifactScroll = $(".artifact-list")?.scrollTop || 0;
  const previousPage = main.dataset.page;
  const focus = FieldMotion.focusedControl(main);
  const before =
    previousPage === "studio" ? FieldMotion.studioSnapshot(main) : null;
  ui.page = Object.hasOwn(pages, location.hash.slice(1))
    ? location.hash.slice(1)
    : "overview";
  const rail = $("#nav");
  if (!rail.children.length) rail.innerHTML = nav();
  FieldMotion.selectNav(rail, ui.page);
  $("#crumb-name").textContent = pages[ui.page][0];
  document.title = "竞野 FIELDWORK · " + pages[ui.page][0];
  main.innerHTML = { overview, calendar, teams, studio, archive }[ui.page]();
  main.dataset.page = ui.page;
  document.body.classList.toggle("in-studio", ui.page === "studio");
  const locationBar = $("#studio-location");
  locationBar.hidden = ui.page !== "studio";
  if (ui.page === "studio") {
    const next = studioLocation(state.projects[ui.pid]);
    if (next !== studioLocationHtml) {
      locationBar.innerHTML = next;
      studioLocationHtml = next;
    }
  }
  if (ui.page === "studio") {
    ProjectAgent.restore(agentScroll);
    if ($(".artifact-list") && before?.room === state.projects[ui.pid]?.room) $(".artifact-list").scrollTop=artifactScroll;
    const input = $("#send-chat input[name=text]");
    if (input && state.projects[ui.pid])
      input.value = ProjectAgent.chatText(state.projects[ui.pid]);
  }
  if (previousPage !== ui.page) {
    FieldMotion.enterPage(main);
  } else {
    FieldMotion.restoreControl(main, focus);
    if (region) FieldMotion.reveal(main.querySelector(region));
  }
  if (ui.page === "studio")
    FieldMotion.restoreStudio(main, before, state.projects[ui.pid]?.room);
}
const mobileNav = window.matchMedia("(max-width: 740px)");
function setMenu(open, returnToTrigger = false) {
  const expanded = open && mobileNav.matches;
  const wasOpen = document.body.classList.contains("menu-open");
  const rail = $("#rail"),
    toggle = $(".mobile-toggle");
  document.body.classList.toggle("menu-open", expanded);
  toggle.setAttribute("aria-expanded", String(expanded));
  rail.inert = mobileNav.matches && !expanded;
  $(".shell").inert = expanded;
  if (expanded)
    rail.querySelector('[aria-current="page"]')?.focus({ preventScroll: true });
  else if (wasOpen && mobileNav.matches)
    (returnToTrigger ? toggle : main).focus({ preventScroll: true });
}
mobileNav.addEventListener("change", () => setMenu(false));
setMenu(false);
$("#nav").addEventListener("click", (event) => {
  if (
    event.target.closest("a") &&
    document.body.classList.contains("menu-open")
  )
    setMenu(false);
});
function go(p) {
  setMenu(false);
  if (location.hash.slice(1) === p) render();
  else location.hash = p;
}
function content(title, html, art = "") {
  return `${art ? `<div class="dialog-art ${art}"></div>` : ""}<div class="dialog-in"><div class="dialog-head"><h2>${str(title)}</h2>${ico("关闭", "close", "x")}</div>${html}</div>`;
}
function modal(html) {
  body.innerHTML = html;
  if (!dlg.open) dlg.showModal();
}
function detail(id) {
  return liveDetail(id);
}
function searchRows(query) {
  const found = events.filter((e) =>
    (e.name + e.alias + e.cat + e.type + e.mode)
      .toLowerCase()
      .includes(query.trim().toLowerCase()),
  );
  return (
    found
      .map(
        (e) =>
          `<button class="result" data-action="detail" data-id="${e.id}">${str(e.name)}${badge(e)}</button>`,
      )
      .join("") || '<p class="empty">没有找到匹配的赛事</p>'
  );
}
function newTeam() {
  modal(
    content(
      "发布队伍招募",
      `<form id="team-form" class="form-grid"><label>参赛项目<select class="field" name="event">${events
        .filter((e) => status(e) !== "已截止" && !state.projects[e.id]?.team)
        .map((e) => `<option value="${e.id}">${e.name}</option>`)
        .join(
          "",
        )}</select></label><label>队伍名称<input name="title" class="field" required maxlength="25"></label><label>招募角色<input name="role" class="field" placeholder="例如，前端开发" required maxlength="25"></label><label>可合作时间<input name="when" class="field" required maxlength="40"></label><label>队伍说明<textarea name="note" class="field" rows="2" required maxlength="120"></textarea></label><label>队伍人数上限<input name="max" class="field" type="number" min="2" max="8" value="3" required></label><button class="button primary">发布招募</button></form>`,
    ),
  );
}
function showAward(id) {
  modal(
    content(
      "记录获奖",
      `<form id="award-form" data-id="${id}" class="form-grid"><p class="subtle">${getEvent(id).name}</p><label>奖项名称<input class="field" name="title" required maxlength="60" placeholder="例如，省级一等奖"></label><label>获奖证明（图片或 PDF，10 MB 以内）<input type="file" class="field" name="proof" accept="image/png,image/jpeg,image/webp,application/pdf" required></label><button class="button primary">保存获奖记录</button></form>`,
    ),
  );
}
function setDate(k) {
  ui.date = k;
  ui.month = new Date(dateOf(k).getFullYear(), dateOf(k).getMonth(), 1, 12);
}
function catalogRefresh(animateFrom = 0) {
  const section = $("#catalog");
  if (!section) return;
  const focus = FieldMotion.focusedControl(section);
  section.outerHTML = catalog();
  const next = $("#catalog");
  FieldMotion.restoreControl(next, focus);
  FieldMotion.revealGroup(
    [...next.querySelectorAll(".card")].slice(animateFrom, animateFrom + 6),
  );
}

document.addEventListener("click", async (ev) => {
  const el = ev.target.closest("[data-action]");
  if (!el) return;
  const a = el.dataset.action,
    id = el.dataset.id;
  if (!events.length && a !== "login") return;
  if (
    [
      "participate",
      "new-team",
      "seek",
      "join",
      "confirm-join",
      "new-plan",
      "save",
    ].includes(a) &&
    !requireUser(a === "participate" ? id : "")
  )
    return;
  if (workspaceAction(a, id)) return;
  switch (a) {
    case "monitor":
    case "monitor-news":
      monitorView();
      break;
    case "monitor-sources":
      monitorView("sources");
      break;
    case "monitor-reports":
      monitorView("reports");
      break;
    case "monitor-issues":
      monitorView("issues");
      break;
    case "login":
    case "register":
      authForm(a, dlg.open && dlg.contains(el) ? $("#auth-form")?.dataset.event || "" : "");
      break;
    case "identity":
      if (!currentUser) {
        authForm();
      } else
        modal(content(userName(), btn("退出账号", "logout", "", "button")));
      break;
    case "logout":
      try {
        await post("/api/auth/logout", {});
        dlg.close();
        await refresh(true);
      } catch (err) {
        toast(err.message);
      }
      break;
    case "private-draft": {
      try {
        const p = await api("/api/draft/" + ui.pid);
        modal(
          content(
            "个人草稿",
            p.tasks
              .map((t) => `<div class="task">${str(t.text)}</div>`)
              .join("") +
              p.files
                .map((f) => `<div class="file-row">${safeFile(f)}</div>`)
                .join("") +
              p.chats
                .map((c) => `<p>${c.text ? str(c.text) : "附件见文件列表"}</p>`)
                .join(""),
          ),
        );
      } catch (err) {
        toast(err.message);
      }
      break;
    }
    case "menu":
      setMenu(true);
      break;
    case "close-menu":
      setMenu(false, true);
      break;
    case "close":
      dlg.close();
      break;
    case "detail":
      detail(id);
      break;
    case "prev-slide":
    case "next-slide":
    case "slide": {
      const size = Math.min(3, events.length);
      const old = ui.slide;
      ui.slide =
        a === "slide"
          ? Number(id)
          : (old + (a === "prev-slide" ? -1 : 1) + size) % size;
      if (old === ui.slide) break;
      const current = $(".hero");
      const focus = FieldMotion.focusedControl(current);
      const art = $(".hero-art", current);
      current.outerHTML = hero();
      const next = $(".hero");
      FieldMotion.swapSlide(
        next,
        art,
        a === "prev-slide" || (a === "slide" && ui.slide < old) ? -1 : 1,
      );
      FieldMotion.restoreControl(next, focus);
      break;
    }
    case "save":
      await commit(
        "bookmark",
        { event: id, value: !state.saved.includes(id) },
        () => {
          if (dlg.open) detail(id);
        },
      );
      break;
    case "saved":
    case "clear-saved":
      ui.shown = 12;
      ui.cat = cats[0];
      ui.filter = "全部状态";
      ui.savedOnly = a === "saved";
      go("overview");
      requestAnimationFrame(() =>
        $("#catalog")?.scrollIntoView({ block: "start" }),
      );
      break;
    case "more":
      ui.shown += 12;
      catalogRefresh(ui.shown - 12);
      break;
    case "cat":
      ui.shown = 12;
      ui.cat = id;
      catalogRefresh();
      break;
    case "grid":
    case "list":
      ui.list = a === "list";
      catalogRefresh();
      break;
    case "filters":
      modal(
        content(
          "筛选报名状态",
          `<div class="actions">${["全部状态", "报名中", "即将开放", "已截止", "分组报名", "待核实"].map((x) => btn(x, "choose-filter", x, "button " + (ui.filter === x ? "dark" : ""))).join("")}</div>`,
        ),
      );
      break;
    case "choose-filter":
      ui.shown = 12;
      ui.filter = id;
      dlg.close();
      catalogRefresh();
      break;
    case "search":
      modal(
        content(
          "搜索赛事",
          `<input id="search-input" aria-label="搜索关键词" class="field" style="width:100%" placeholder="输入赛事名称、类别或方向"><div id="search-results">${searchRows("")}</div>`,
        ),
      );
      $("#search-input").focus();
      break;
    case "day":
    case "pick-date":
      if (dlg.open) dlg.close();
      setDate(id);
      if (ui.page === "calendar") render(".day-notes");
      else go("calendar");
      break;
    case "calendar":
      go("calendar");
      break;
    case "prev-month":
    case "next-month":
      ui.month = new Date(
        ui.month.getFullYear(),
        ui.month.getMonth() + (a === "prev-month" ? -1 : 1),
        1,
        12,
      );
      ui.date = dayKey(ui.month);
      render(".calendar-grid, .month-list");
      break;
    case "today":
      setDate(today);
      render(".day-notes");
      break;
    case "participate":
      await joinPlan(id);
      break;
    case "project":
      ui.pid = id;
      ui.studioMode = "agent";
      if (dlg.open) dlg.close();
      go("studio");
      break;
    case "new-team":
      newTeam();
      break;
    case "seek":
      modal(
        content(
          "发布找队需求",
          `<form id="seek-form" class="form-grid"><label>目标赛事<select class="field" name="event">${events
            .filter(
              (e) => status(e) !== "已截止" && !state.projects[e.id]?.team,
            )
            .map((e) => `<option value="${e.id}">${e.name}</option>`)
            .join(
              "",
            )}</select></label><label>我能承担的角色<input class="field" name="role" required maxlength="30"></label><label>可投入时间与经验<textarea class="field" name="note" required maxlength="150"></textarea></label><button class="button primary">发布需求</button></form>`,
        ),
      );
      break;
    case "invite": {
      const s = state.seekers.find((x) => x.id === id);
      if (s)
        await commit("invite", { event: s.event, seek: id }, () =>
          toast("已发送邀请"),
        );
      break;
    }
    case "decline": {
      const t = state.teams.find((x) => x.id === id);
      if (t) await commit("decline", { event: t.event, team: id });
      break;
    }
    case "remove-seek": {
      const item = state.seekers.find((x) => x.id === id);
      if (item) await commit("remove-seek", { event: item.event, id });
      break;
    }
    case "final-file": {
      const p = state.projects[ui.pid];
      await commit("final", { id, room: p.room });
      break;
    }
    case "join": {
      const t = state.teams.find((x) => x.id === id);
      if (t)
        modal(
          content(
            "加入「" + t.title + "」",
            `<p class="subtle">此队伍将关联到你的「${getEvent(t.event).name}」项目。原有个人任务和文件保存在个人草稿中。</p><div class="actions" style="margin-top:16px">${btn("确认加入", "confirm-join", t.id, "button primary")}</div>`,
          ),
        );
      break;
    }
    case "confirm-join": {
      const t = state.teams.find((x) => x.id === id);
      if (t)
        await commit("join", { event: t.event, team: t.id }, () => {
          dlg.close();
          toast("已加入队伍");
        });
      break;
    }
    case "award":
      showAward(id);
      break;
  }
});
document.addEventListener("change", async (ev) => {
  const el = ev.target;
  const p = state.projects[ui.pid];
  if (el.matches("[data-task]")) {
    await commit("stage", {
      room: p.room,
      index: Number(el.dataset.task),
      stage: el.checked ? "done" : "todo",
    });
    if (el.isConnected) el.checked = p.tasks[Number(el.dataset.task)].done;
  }
  if (el.matches("[data-upload]") && el.files.length) {
    try {
      const payload = await uploadPayload(el.files[0]);
      await commit(
        "file",
        {
          event: p.event,
          room: p.room,
          chat: el.dataset.upload === "chat",
          ...payload,
        },
        () => toast("文件已保存"),
      );
    } catch (err) {
      toast(err.message);
    }
  }
});
document.addEventListener("input", (ev) => {
  if (ev.target.id === "search-input")
    $("#search-results").innerHTML = searchRows(ev.target.value);
});
document.addEventListener("submit", async (ev) => {
  const form = ev.target;
  ev.preventDefault();
  const fd = new FormData(form),
    v = (k) => String(fd.get(k) || "").trim();
  if (form.id === "auth-form") {
    const pendingEvent = form.dataset.event;
    const submit = form.querySelector("button");
    submit.disabled = true;
    try {
      await post("/api/auth/" + form.dataset.mode, {
        name: v("name"),
        password: fd.get("password"),
      });
      await refresh(true);
      if (!form.isConnected || !dlg.open) return;
      dlg.close();
      if (pendingEvent && getEvent(pendingEvent)) {
        await detail(pendingEvent);
        if (!state.projects[pendingEvent]) await joinPlan(pendingEvent);
      } else toast("已进入个人工作区");
    } catch (err) {
      form.querySelector(".form-error").textContent = err.message;
    } finally {
      submit.disabled = false;
    }
    return;
  }
  if (!requireUser() || writePending) return;
  const data = Object.fromEntries(fd),
    projectId = ui.pid;
  const actions = {
    "team-form": "create-team",
    "seek-form": "seek",
    "plan-form": "plan",
    "work-form": "work",
    "award-form": "award",
    "add-task": "task",
    "send-chat": "chat",
  };
  const op = actions[form.id];
  if (!op) return;
  data.event = data.event || form.dataset.id || projectId;
  if (state.projects[data.event]) data.room = state.projects[data.event].room;
  if (op === "create-team") data.max = Number(data.max);
  if (op === "award") {
    try {
      Object.assign(data, await uploadPayload(fd.get("proof")));
      delete data.proof;
    } catch (err) {
      toast(err.message);
      return;
    }
  }
  await commit(op, data, () => {
    if (op === "chat")
      ProjectAgent.clearChat(state.projects[data.event], data.text);
    if (op === "plan") {
      setDate(data.date);
      render();
    }
    if (dlg.open) dlg.close();
    if (op === "chat" || op === "task") {
      const input = $(
        op === "chat" ? "#send-chat input[name=text]" : "#add-task input",
      );
      input?.focus();
      const list = $(".chat-list");
      if (list) list.scrollTop = list.scrollHeight;
    } else if (op === "award") {
      toast("奖项和证明已归档", "award");
    } else toast("已保存");
  });
});
document.addEventListener("keydown", (ev) => {
  if (
    ev.key === "/" &&
    !dlg.open &&
    !ev.target.matches("input,textarea,select")
  ) {
    ev.preventDefault();
    $(".search-open").click();
  }
  if (ev.key === "Escape" && !dlg.open) setMenu(false, true);
});
dlg.addEventListener("click", (ev) => {
  if (ev.target === dlg) {
    const r = dlg.getBoundingClientRect();
    if (
      ev.clientX < r.left ||
      ev.clientX > r.right ||
      ev.clientY < r.top ||
      ev.clientY > r.bottom
    )
      dlg.close();
  }
});
window.addEventListener("hashchange", () => {
  if (dlg.open) dlg.close();
  setMenu(false);
  render();
  window.scrollTo(0, 0);
});
document
  .querySelectorAll("[data-i]")
  .forEach((el) => (el.innerHTML = icon(el.dataset.i)));
start();
