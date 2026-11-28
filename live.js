"use strict";
let currentUser = null,
  sourceNews = [],
  revision = -1,
  intervalSeconds = 300,
  fetching = null;
let networkOnline = false,
  pendingPaint = false,
  writePending = false;
let visibleCatalog = "",
  lastStrip = "";
const emptyState = () => ({
  saved: [],
  projects: {},
  teams: [],
  seekers: [],
  notes: [],
});
function userName() {
  return currentUser?.name || "访客";
}
function formatStamp(s) {
  if (!s) return "尚无记录";
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date(s));
}
function verifiedStatus(e) {
  if (!e.success) return "待核实";
  if (
    !["已同步", "仅页面变更"].includes(e.health) ||
    Date.now() - Date.parse(e.success) > 24 * 3600000
  )
    return "待核实";
  const groups = registrationGroups(e);
  if (groups.length) {
    if (groups.some(d => deadlineReview(d))) return "待核实";
    if (groups.every(d => today > d.day)) return "已截止";
    if (groups.every(d => d.open && today < d.open)) return "即将开放";
    if (groups.every(d => d.open && d.open <= today && today <= d.day)) return "报名中";
    return "分组报名";
  }
  if (e.registrationState === "已截止") return "已截止";
  if (!e.end || !e.open) return "待核实";
  if (today < e.open) return "即将开放";
  if (e.startTime && Date.now() < Date.parse(e.startTime)) return "即将开放";
  if (e.endTime && Date.now() > Date.parse(e.endTime)) return "已截止";
  return today > e.end ? "已截止" : "报名中";
}
async function api(path, options = {}) {
  const response = await fetch(path, {
    credentials: "same-origin",
    cache: "no-store",
    ...options,
  });
  const payload = await response
    .json()
    .catch(() => ({ error: "服务暂不可用" }));
  if (!response.ok) throw new Error(payload.error || "请求失败");
  return payload;
}
const post = (path, data) =>
  api(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
function paintIdentity() {
  const label = $(".rail-foot");
  label.innerHTML = `<span class="local-dot"></span>${networkOnline ? "已连接竞野服务" : "连接恢复中"}`;
  $("#identity").innerHTML =
    `<span class="avatar">${currentUser ? str(userName()[0]) : icon("user")}</span><span><b>${currentUser ? str(userName()) : "登录 / 注册"}</b><small>${currentUser ? "个人工作区" : "保存赛事与参赛项目"}</small></span>${icon("chevron-right")}`;
}
function canPaint() {
  return (
    !dlg.open &&
    !document.activeElement?.matches(
      "input,textarea,select,[contenteditable=true]",
    ) &&
    !writePending
  );
}
function applySnapshot(data, force) {
  const oldRev = revision,
    sameUser = currentUser?.id === data.user?.id;
  if (!force && sameUser && data.revision < revision) return;
  const detailId = dlg.open ? $("#event-news")?.dataset.event : null;
  const viewed = detailId ? getEvent(detailId) : null;
  if (!sameUser) {
    ProjectAgent.logout();
    ui.pid = "";
  }
  ProjectAgent.engine(data.agentEngine);
  const sameWorkspace =
    sameUser &&
    today === data.today &&
    JSON.stringify(state) === JSON.stringify(data.state);
  const previousCatalog = visibleCatalog;
  currentUser = data.user;
  events = data.events;
  state = data.state;
  sourceNews = data.news;
  revision = data.revision;
  intervalSeconds = data.interval;
  if (!today || ui.date === today) ui.date = data.today;
  if (!today)
    ui.month = new Date(
      dateOf(data.today).getFullYear(),
      dateOf(data.today).getMonth(),
      1,
      12,
    );
  today = data.today;
  visibleCatalog = JSON.stringify(
    events.map((e) => [
      e.id,
      e.open,
      e.end,
      e.endTime,
      e.delivery,
      e.deadlines?.registration?.confirmed, e.deadlines?.delivery?.confirmed,
      Object.values(e.deadlines || {}).map(d => d && [d.day, d.instant, d.open, d.confirmed, d.scope, d.previous?.day]),
      e.health,
      e.subscription?.health,
      e.subscription?.item_count,
      e.directory?.health,
      e.directory?.item_count,
      verifiedStatus(e),
    ]),
  );
  networkOnline = true;
  paintIdentity();
  const panel = dlg.open ? $("#active-monitor") : null;
  if (panel && !force) monitorView(panel.dataset.view);
  if (
    viewed &&
    !force &&
    (getEvent(detailId)?.checked !== viewed.checked ||
      getEvent(detailId)?.subscription?.checked !==
        viewed.subscription?.checked ||
      getEvent(detailId)?.directory?.checked !== viewed.directory?.checked)
  )
    liveDetail(detailId);
  if (!force && sameWorkspace && previousCatalog === visibleCatalog) {
    const strip = $(".news-strip");
    if (strip) {
      const next = monitorBar();
      if (next !== lastStrip) {
        strip.outerHTML = next;
        lastStrip = next;
      }
    }
    return;
  }
  const active = state.projects[ui.pid];
  const shownAgent = $(".agent-panel[data-agent-room]");
  const changedRoom =
    ui.page === "studio" && main.dataset.room !== (active?.room || "");
  const changedThread =
    shownAgent && Number(shownAgent.dataset.thread) !== active?.agentThread;
  if (
    force ||
    !sameUser ||
    oldRev < 0 ||
    changedRoom ||
    changedThread ||
    canPaint()
  ) {
    pendingPaint = false;
    render();
  } else {
    pendingPaint = true;
    const chat = $(".chat-list"),
      p = state.projects[ui.pid];
    if (ui.page === "studio" && p) {
      ProjectAgent.sync(p);
      ProjectSpace.syncArtifacts(p);
    }
    if (chat && p) {
      const previousChat = FieldMotion.chatSnapshot(chat);
      const fragment = document.createElement("template");
      fragment.innerHTML = projectChat(p);
      chat.replaceChildren(
        ...fragment.content.querySelector(".chat-list").childNodes,
      );
      const count = $(".chat-panel .counter");
      if (count) count.textContent = p.chats.length;
      FieldMotion.restoreChat(chat, previousChat);
    }
  }
}
async function refresh(force = false) {
  if (fetching) {
    await fetching;
    if (!force) return;
  }
  const promise = api("/api/state").then((data) => applySnapshot(data, force));
  fetching = promise;
  try {
    await promise;
  } finally {
    if (fetching === promise) fetching = null;
  }
}
async function watch() {
  for (;;) {
    try {
      const x = await api("/api/wait?revision=" + revision);
      if (x.revision !== revision || !networkOnline) await refresh();
      if (x.retryAfter) await new Promise((r) => setTimeout(r, x.retryAfter));
    } catch {
      networkOnline = false;
      paintIdentity();
      await new Promise((r) => setTimeout(r, 3500));
    }
  }
}
function authForm(mode = "login", pendingEvent = "") {
  const reg = mode === "register";
  modal(
    content(
      reg ? "创建竞野账号" : "登录竞野",
      `<form class="form-grid" id="auth-form" data-mode="${mode}" data-event="${str(pendingEvent)}">${pendingEvent ? `<p class="subtle">登录后将加入「${str(getEvent(pendingEvent).name)}」的参赛计划。</p>` : ""}<label>用户名<input class="field" name="name" maxlength="40" required autocomplete="username"></label><label>密码<input class="field" name="password" type="password" minlength="8" maxlength="128" required autocomplete="${reg ? "new-password" : "current-password"}" placeholder="至少 8 个字符"></label><p class="form-error" role="alert"></p><button class="button primary">${reg ? "创建账号" : "登录工作区"}</button></form>${btn(reg ? "已有账号，去登录" : "还没有账号？创建账号", reg ? "login" : "register", "", "text-btn")}`,
    ),
  );
}
function requireUser(pendingEvent = "") {
  if (currentUser) return true;
  authForm("login",pendingEvent);
  return false;
}
async function joinPlan(id) {
  await commit("participate", {event:id}, () => {detail(id); toast("已加入参赛计划");});
}
async function commit(op, data = {}, after) {
  if (!requireUser() || writePending) return;
  writePending = true;
  try {
    await post("/api/command", { event: data.event || ui.pid, ...data, op });
    await refresh(true);
    if (after) after();
  } catch (err) {
    toast(err.message);
    if (dlg.open) {
      let el = $(".form-error", dlg);
      if (!el) {
        el = document.createElement("p");
        el.className = "form-error";
        el.role = "alert";
        $("#dialog-body").append(el);
      }
      el.textContent = err.message;
    }
  } finally {
    writePending = false;
  }
}
function officialLevel(e) {
  if (!e.success || Date.now() - Date.parse(e.success) > 86400000)
    return "issue";
  return e.health === "已同步"
    ? "notice"
    : e.health === "仅页面变更"
      ? "page"
      : "issue";
}
function officialLabel(e) {
  if (officialLevel(e) === "notice")
    return e.knownOnly ? "跟踪已知官方公告" : "已读公告或赛期";
  if (officialLevel(e) === "page") return "仅跟踪网页变化";
  if (e.success && ["已同步", "仅页面变更"].includes(e.health))
    return "上次读取已过期";
  return e.health;
}
function feedLabel(e, key = "subscription") {
  const f = e[key];
  if (!f) return "待首次检查";
  if (f.health !== "已检查") return f.health;
  return f.item_count ? `本轮匹配 ${f.item_count} 条` : "本轮暂无匹配";
}
function secondaryRows(rows) {
  const listings = rows.filter((n) => n.channel === "平台收录");
  return `<h3 class="news-title">高校与媒体资讯</h3>${noticeRows(
    rows.filter((n) => n.channel === "公开资讯"),
    true,
  )}
      <h3 class="news-title">赛氪赛事记录</h3><p class="subtle">包含往届记录。平台所列报名时间供核对。</p>${listings.length ? listings.map((n) => `<a class="notice" href="${str(n.url)}" target="_blank" rel="noopener noreferrer"><span class="tag">赛氪</span><span>${str(n.title)}<small>${str(n.organiser)}${n.starts && n.ends ? " · 平台报名期 " + str(n.starts) + " 至 " + str(n.ends) : ""}</small></span>${icon("arrow-up-right")}</a>`).join("") : '<p class="subtle">暂无匹配的平台记录。</p>'}`;
}
function monitorBar() {
  const count = events.filter((e) => officialLevel(e) === "notice").length;
  const first =
    sourceNews.find((n) => n.published && !n.title.endsWith("首次收录")) || sourceNews[0];
  return `<section class="news-strip"><button data-action="monitor">${icon("timeline")}<span>赛事监控</span><strong>${count}<small> / ${events.length} 项已读官方公告或赛期</small></strong></button>${first ? `<a href="${str(first.url)}" target="_blank" rel="noopener noreferrer">${str(first.title)}</a>` : ""}${btn("查看监控", "monitor", "", "text-btn", "arrow-up-right")}</section>`;
}
function noticeRows(rows, publicFeed = false) {
  if (!rows.length)
    return `<p class="subtle">${publicFeed ? "暂无匹配的公开资讯。" : "尚未收录可识别的官方公告。"}</p>`;
  return rows
    .map((n) => {
      const label = publicFeed
        ? str(n.publisher) + (/校内|校级|校赛|本校/.test(n.title) ? " · 校内安排" : "")
        : n.baseline
          ? "首次收录"
          : "发现更新";
      const date = n.published ? "发布日期 " + str(n.published) + " · " : "";
      const kind = / · (?:页面内容更新|首次收录)$/.test(n.title) ? "网页" : / · (?:官方赛期信息变更|首次读到官方赛期)$/.test(n.title) ? "赛期" : n.kind;
      return `<a class="notice" href="${str(n.url)}" target="_blank" rel="noopener noreferrer"><span class="tag">${str(kind)}</span><span>${str(n.title)}<small>${date}${label} · 收录于 ${formatStamp(n.found)}</small></span>${icon("arrow-up-right")}</a>`;
    })
    .join("");
}
async function monitorView(view = "news") {
  const issues = events.filter((e) => officialLevel(e) === "issue");
  const pages = events.filter((e) => officialLevel(e) === "page").length;
  const notices = events.length - pages - issues.length;
  const checked = events.filter(
    (e) =>
      e.subscription?.health === "已检查" &&
      Date.now() - Date.parse(e.subscription.checked) < 86400000,
  ).length;
  const tabs = [
    ["news", "官方动态"],
    ["reports", "公开资讯"],
    ["sources", "逐项状态"],
    ["issues", "官网待处理 " + issues.length],
  ];
  const rows = (view === "issues" ? issues : events)
    .map(
      (e) =>
        `<div class="source-line"><button class="source-event" data-action="detail" data-id="${str(e.id)}">${str(e.name)}</button><b>${str(officialLabel(e))}</b><small><a href="${str(e.url)}" target="_blank" rel="noopener noreferrer">官网 ↗</a> · 检查 ${formatStamp(e.checked)} · 最近成功 ${formatStamp(e.success)}<br>新闻订阅 ${str(feedLabel(e))} · ${formatStamp(e.subscription?.checked)}<br>赛氪检索 ${str(feedLabel(e, "directory"))} · ${formatStamp(e.directory?.checked)}</small></div>`,
    )
    .join("");
  const previouslyOpen = $("#active-monitor")?.dataset.view === view;
  const scroll = previouslyOpen ? dlg.scrollTop : 0;
  modal(
    content(
      "赛事监控",
      `<p class="subtle" id="active-monitor" data-view="${str(view)}">共 ${events.length} 项赛事。已读官方公告或赛期 ${notices} 项，仅跟踪网页变化 ${pages} 项，官网待处理 ${issues.length} 项。</p><p class="subtle">官网每轮结束 ${Math.round(intervalSeconds / 60)} 分钟后复查。公开资讯按赛事每小时检索，最近一天有 ${checked} 项新闻订阅读取成功，${events.filter((e) => e.directory?.health === "已检查" && Date.now() - Date.parse(e.directory.checked) < 86400000).length} 项赛氪检索成功。</p><div class="monitor-tabs">${tabs.map(([key, label]) => btn(label, "monitor-" + key, "", "button " + (view === key ? "dark" : ""))).join("")}</div>${view === "news" ? noticeRows(sourceNews) : view === "reports" ? '<div id="public-reports">正在读取公开资讯…</div>' : rows || '<p class="subtle">本轮没有待处理的官网。</p>'}`,
    ),
  );
  if (previouslyOpen) dlg.scrollTop = scroll;
  if (view === "reports") {
    const target = $("#public-reports");
    try {
      const news = await api("/api/public-news");
      if (target.isConnected) target.innerHTML = secondaryRows(news);
    } catch {
      if (target.isConnected) target.textContent = "暂时无法读取公开资讯。";
    }
  }
}
function deadlineReview(deadline) {
  return !deadline.confirmed || Date.now() - Date.parse(deadline.verified) > 86400000;
}
function deadlineLabel(deadline, format, fallback) {
  if (!deadline) return fallback;
  return format(deadline.day) + (deadlineReview(deadline) ? " · 待复核" : "");
}
function registrationGroups(e) {
  return Object.entries(e.deadlines || {}).filter(([key, d]) => key.startsWith("registration-") && d).map(([, d]) => d);
}
function registrationLabel(e, format, fallback) {
  if (registrationGroups(e).length) return "按组别查看";
  return deadlineLabel(e.deadlines?.registration, format, fallback);
}
function deadlineTitle(kind, d) {
  const type = kind.startsWith("registration-") ? "registration" : kind;
  return [d.label, agendaTypes[type]].filter(Boolean).join(" · ");
}
function registrationPeriod(e) {
  if (registrationGroups(e).length) return "各参赛组别的截止日期见下方";
  const previous = e.deadlines?.registration && deadlineReview(e.deadlines.registration);
  if (e.open && e.end) return e.open + " 至 " + e.end + (previous ? "（上次官方日期，待复核）" : "");
  if (e.registrationState) return e.registrationState + (verifiedStatus(e) === "待核实" ? "（上次官网声明，待复核）" : "");
  return "等待当届官方时间";
}
function deadlineDetails(e) {
  return Object.entries(e.deadlines || {}).filter(([,d]) => d).map(([kind,d]) => {
    const display = (v) => v.day + (v.instant ? " " + v.instant.slice(11,16) + "（北京时间）" : "");
    const label = deadlineReview(d) ? "上次官方日期 · 待复核" : "官方日期";
    return `<dt>${str(deadlineTitle(kind, d))}</dt><dd>${label} · ${str(display(d))}
      ${kind.startsWith("registration-") ? `<small class="evidence">${str(d.evidence)}</small>` : ""}
      ${d.previous ? `<small class="evidence">日期更新 · 原 ${str(display(d.previous))} → 现 ${str(display(d))} · <a target="_blank" rel="noopener noreferrer" href="${str(d.previous.url)}">上次依据 ↗</a></small>` : ""}
      <small class="evidence">核实于 ${formatStamp(d.verified)} · <a target="_blank" rel="noopener noreferrer" href="${str(d.url)}">查看官方依据 ↗</a>${kind.startsWith("registration-") && state.projects[e.id] ? " · " + btn("在日历中查看", "day", d.day, "text-btn") : ""}</small></dd>`;
  }).join("");
}
async function liveDetail(id) {
  const e = getEvent(id);
  if (!e) return;
  modal(
    content(
      e.name,
      `<div class="actions">${badge(e)}<span class="tag">${str(e.cat)}</span></div><dl class="dialog-info"><dt>适用赛事或赛道</dt><dd>${str(e.dateScope)}</dd><dt>报名时间</dt><dd>${str(registrationPeriod(e))}${e.evidence ? `<small class="evidence"><a href="${str(e.evidenceUrl || e.url)}" target="_blank" rel="noopener noreferrer">${str(e.evidence)} ↗</a></small>` : ""}</dd>${deadlineDetails(e)}${e.directoryNo ? `<dt>目录收录</dt><dd><a class="reference" href="https://ifcen.sysu.edu.cn/sites/default/files/2026-01/2025年教育部认可的全国大学生学科竞赛目录清单.pdf" target="_blank" rel="noopener noreferrer">高校转载的 2025 年目录 · 第 ${e.directoryNo} 项 ↗</a></dd>` : ""}<dt>官网监控</dt><dd>${str(officialLabel(e))} · ${formatStamp(e.checked)}</dd><dt>最近成功</dt><dd>${formatStamp(e.success)}</dd><dt>新闻订阅</dt><dd>${str(feedLabel(e))} · ${formatStamp(e.subscription?.checked)}</dd><dt>赛氪检索</dt><dd>${str(feedLabel(e, "directory"))} · ${formatStamp(e.directory?.checked)}</dd></dl><div class="actions">${state.projects[id] ? btn("进入项目", "project", id, "button primary", "arrow-right") + (e.deadlines?.registration ? btn("在日历中查看","day",e.deadlines.registration.day,"button","calendar-event") : "") : btn("加入参赛计划", "participate", id, "button primary", "plus")}${e.url ? `<a class="button" href="${str(e.home || e.url)}" target="_blank" rel="noopener noreferrer">前往官网 ${icon("arrow-up-right")}</a>` : ""}${btn(state.saved.includes(id) ? "取消收藏" : "收藏", "save", id, "button", "bookmark")}</div><p class="note">加入计划后会建立项目，并同步已确认的日期。正式报名请按主办方及本校要求办理。</p>${e.stages?.length ? `<h3 class="news-title">主办方赛程</h3><ul class="official-stages">${e.stages.map((stage) => `<li>${str(stage)}</li>`).join("")}</ul>` : ""}<h3 class="news-title">来源站公告</h3><div id="event-news" data-event="${id}" aria-live="polite">正在读取公告…</div>`,
      e.art,
    ),
  );
  if(window.parent!==window && document.referrer){
    window.parent.postMessage({type:"fieldwork.event-view",id:e.id},new URL(document.referrer).origin);
  }
  const target = $("#event-news");
  try {
    const rows = await api("/api/news/" + id);
    if (target.isConnected)
      target.innerHTML =
        noticeRows(rows.filter((n) => !n.channel)) + secondaryRows(rows);
  } catch {
    if (target.isConnected) target.textContent = "公告读取失败，请重新打开。";
  }
}
async function uploadPayload(file) {
  if (!file || !file.size || file.size > 10 * 1024 * 1024)
    throw new Error("请选择 10 MB 以内的非空文件");
  const base64 = await new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(",")[1]);
    r.onerror = () => reject(new Error("文件读取失败"));
    r.readAsDataURL(file);
  });
  return { name: file.name, base64 };
}
async function start() {
  try {
    await refresh(true);
    const selected = new URLSearchParams(location.search).get("event");
    if (selected && getEvent(selected)) detail(selected);
    watch();
  } catch {
    main.innerHTML = `<section class="panel workspace-empty">${icon("alert-circle")}<h2>竞野服务尚未连接</h2><p>在项目目录运行 python server.py 后打开工作区。</p><a class="button primary" href="http://127.0.0.1:8765/">打开本机服务</a></section>`;
    paintIdentity();
  }
}
document.addEventListener("focusout", () =>
  setTimeout(() => {
    if (pendingPaint && canPaint()) {
      pendingPaint = false;
      render();
    }
  }, 80),
);
