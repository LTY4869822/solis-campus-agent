// Fieldwork owns its navigation, account and projects; Solis owns the surrounding workspace.
let competitionPort=0;
let competitionRequest=0;
let competitionEvents=new Map();
let deadlineFilter={state:"known",group:"",after:"",before:""};

function contestDashboard() {
  return `<section class="scrollview"><div class="interior contest-space">${mobileTabs("domain")}
    <div class="hero" style="--photo:url('assets/fieldwork-hero.webp')"><div><h1>竞赛空间</h1>
    <p>竞野赛事目录、报名日历与参赛项目</p>
    <button class="enter" data-act="competitionOpen" disabled>进入竞赛工作台 ${icon("arrow-up-right")}</button></div></div>
    <div id="competition-dashboard" aria-live="polite"><p class="psub">正在读取竞野数据…</p></div>
    <div class="card"><div class="sectionhead"><h2>新发现的竞赛</h2><small>按来源发现 · 资格待核实</small></div>
    <div class="discovery-filters"><select id="social-platform" aria-label="发布平台"><option value="">全部平台</option><option value="wechat">公众号</option><option value="douyin">抖音</option><option value="x">X</option><option value="organizer">赛事与高校公告</option></select>
    <select id="social-category" aria-label="线索类别"><option value="">全部类别</option>${["黑客松","数学与建模","计算机与人工智能","创新创业","艺术与设计","工程与科技","自然科学","商业与社会科学","综合竞赛"].map(c=>"<option>"+c+"</option>").join("")}</select></div>
    <div id="social-events" aria-live="polite">正在读取线索…</div></div>
    <div class="card" id="liveTasks" aria-live="polite"><h2>我的执行待办</h2></div></div></section>`;
}

function contestDate(d,today) {
  const time=d.instant?new Date(d.instant):null;
  const clock=time && Number.isFinite(+time)?new Intl.DateTimeFormat("zh-CN",{
    timeZone:"Asia/Shanghai",hour:"2-digit",minute:"2-digit",hourCycle:"h23"}).format(time):"";
  const closed=clock?+time<=Date.now():d.day<today;
  return `${d.day}${clock?" "+clock+" 北京时间":""} · ${!d.confirmed?"待复核":closed?"已截止":"截止"}`;
}

function contestSummary(data) {
  const events=data.events, planned=new Set(data.planned);
  const dates=events.flatMap(e=>Object.entries(e.deadlines||{})
    .filter(([k,d])=>k.startsWith("registration") && d?.day).map(([,d])=>({e,d})));
  const covered=new Set(dates.map(x=>x.e.id)).size;
  const unknown=events.filter(e=>!Object.entries(e.deadlines||{}).some(([k,d])=>k.startsWith("registration") && d?.confirmed)).length;
  const stats=[["收录赛事",events.length],["有报名截止记录",covered],["我的收藏",data.account?data.saved.length:"—"],["参赛计划",data.account?planned.size:"—"]];
  const tiles=stats.map(([label,n])=>`<div class="tile"><div class="metrichead">${label}</div><div class="number">${n}</div></div>`).join("");
  dates.sort((a,b)=>{
    const personal=Number(planned.has(b.e.id))-Number(planned.has(a.e.id));
    const aPast=a.d.day<data.today, bPast=b.d.day<data.today;
    return personal || Number(aPast)-Number(bPast) || (aPast?b.d.day.localeCompare(a.d.day):a.d.day.localeCompare(b.d.day));
  });
  const matching=dates.filter(({d})=>{
    const ended=d.instant?Date.parse(d.instant)<=Date.now():d.day<data.today;
    const f=deadlineFilter;
    return (!f.group || (d.label||"").includes(f.group) || (d.scope||"").includes(f.group)) &&
       (!f.after||d.day>=f.after) && (!f.before||d.day<=f.before) &&
       (f.state==="known" || (f.state==="upcoming"&&d.confirmed&&!ended) ||
        (f.state==="closed"&&d.confirmed&&ended) || (f.state==="open"&&d.confirmed&&!ended&&d.open&&d.open<=data.today));
  });
  const pending=events.filter(e=>{
    if(deadlineFilter.after || deadlineFilter.before)return false;
    const records=Object.entries(e.deadlines||{}).filter(([k,d])=>k.startsWith("registration") && d &&
      (!deadlineFilter.group || (d.label||"").includes(deadlineFilter.group) || (d.scope||"").includes(deadlineFilter.group)));
    return (!deadlineFilter.group || records.length>0) && !records.some(([,d])=>d.confirmed);
  });
  const rows=deadlineFilter.state==="unknown"?pending.map(e=>`<button class="contest-deadline" data-act="competitionEvent" data-id="${esc(e.id)}"><span>${esc(e.name)}<small>报名日期待核实</small></span></button>`).join(""):matching.map(({e,d})=>{
    const group=d.label||d.scope;
    const prefix=group && group!==e.name?esc(group)+" · ":"";
    return `<button class="contest-deadline" data-act="competitionEvent" data-id="${esc(e.id)}">
      <span><b>${esc(e.name)}</b><small>${prefix}${esc(contestDate(d,data.today))}</small></span>${icon("chevron-right")}</button>`;
  }).join("");
  const shortcuts=[["calendar","竞赛日历","calendar-event"],["teams","组队大厅","users"],["studio","项目推进","folders"],["archive","我的项目","briefcase"]];
  return `<div class="stats contest-stats">${tiles}</div><div class="duo">
    <div class="card"><h2>报名截止记录</h2><p class="psub">已核验 ${events.length-unknown} 项 · 待核实 ${unknown} 项</p><details id="deadline-controls"><summary>筛选截止记录</summary><div class="discovery-filters"><select aria-label="报名状态" data-deadline="state">${[["known","全部有日期记录"],["upcoming","截止日在未来"],["open","已知开放报名"],["closed","已截止"],["unknown","日期待核实"]].map(([v,t])=>`<option value="${v}" ${v===deadlineFilter.state?"selected":""}>${t}</option>`).join("")}</select><input placeholder="组别" aria-label="组别" data-deadline="group" value="${esc(deadlineFilter.group)}"><input type="date" aria-label="截止起日" data-deadline="after" value="${esc(deadlineFilter.after)}"><input type="date" aria-label="截止止日" data-deadline="before" value="${esc(deadlineFilter.before)}"></div></details><div class="deadline-list">${rows||'<p class="psub">当前条件下没有匹配的报名截止记录。</p>'}</div></div>
    <div class="card"><h2>竞赛工作台</h2><p class="psub">${data.account?"竞野账号 · "+esc(data.account):"访客可浏览赛事，登录竞野后可同步收藏与参赛计划。"}</p>
    ${shortcuts.map(([id,label,ic])=>`<button class="contest-link" data-act="competitionOpen" data-id="${id}">${icon(ic)}${label}${icon("chevron-right")}</button>`).join("")}</div></div>`;
}

async function loadCompetition() {
  const host=$("#competition-dashboard");
  if(!host)return;
  const revision=++competitionRequest, enter=document.querySelector(".contest-space .enter");
  try {
    const data=await agentApi("/api/competition");
    if(!host.isConnected || revision!==competitionRequest)return;
    competitionPort=data.port;
    competitionEvents=new Map(data.events.map(e=>[e.id,e]));
    const expanded=host.querySelector("#deadline-controls")?.open;
    host.innerHTML=contestSummary(data);
    host.querySelector("#deadline-controls").open=!!expanded;
    host.onchange=e=>{if(e.target.dataset.deadline){deadlineFilter[e.target.dataset.deadline]=e.target.value;host.innerHTML=contestSummary(data);host.querySelector("#deadline-controls").open=true}};
    enter.disabled=false;
  } catch {
    if(!host.isConnected || revision!==competitionRequest)return;
    enter.disabled=true;
    host.innerHTML='<div class="card"><p>暂时无法读取竞野工作区。</p><button class="pill" data-act="retryCompetition">重新连接</button></div>';
  }
}

function openCompetition(page="overview",event="") {
  if(!competitionPort)return;
  const workspace=$("#competition-module");
  let frame=workspace.querySelector("iframe");
  const target=new URL("/",location.href);
  target.port=String(competitionPort);
  if(event)target.searchParams.set("event",event);
  if(frame)frame.referrerPolicy="origin";
  target.hash=page||"overview";
  if(!frame){
    frame=document.createElement("iframe");
    frame.title="竞野竞赛工作台";
    frame.referrerPolicy="origin";
    frame.src=target.href;
    workspace.append(frame);
  }else if(page || event){
    frame.src=target.href;
  }
  ui.contestOpen=true;
  closeMobile();
  if(event)rememberContest(event);
  else logMemory("进入了竞野"+({calendar:"竞赛日历",teams:"组队大厅",studio:"项目推进",archive:"我的项目"}[page]||"竞赛工作台"));
  save();render();
}

function rememberContest(id){
  const e=competitionEvents.get(id);
  if(!s.remember || !e)return;
  if(s.memories[0]?.eventId===id && Date.now()-s.memories[0].visited<3000)return;
  s.memories=[{eventId:id,eventName:e.name,visited:Date.now(),text:"查看了「"+e.name+"」",when:"本机记录"},...s.memories].slice(0,40);
  save();
}
window.addEventListener("message",event=>{
  const frame=document.querySelector("#competition-module iframe");
  if(frame && event.source===frame.contentWindow && event.origin===new URL(frame.src).origin &&
     event.data?.type==="fieldwork.event-view")rememberContest(event.data.id);
});

function returnToContest() {
  ui.contestOpen=false;
  $("#competition-module").replaceChildren();
  render();
}

window.addEventListener("focus",()=>{if($("#competition-dashboard"))loadCompetition()});

let socialRequest=0;
async function loadSocialEvents(){
  const host=document.querySelector("#social-events");
  if(!host || document.hidden)return;
  const revision=++socialRequest;
  const filters=new URLSearchParams({platform:$("#social-platform").value,category:$("#social-category").value});
  try{
    const data=await agentApi("/api/competition/discoveries?"+filters);
    if(!host.isConnected || revision!==socialRequest)return;
    const rows=data.events.map(e=>'<article class="social-item"><b>'+esc(e.name)+'</b><p class="social-meta">'+
      esc(e.category)+' · 发布于 '+esc(new Date(e.published*1000).toLocaleDateString())+' · '+(e.end_day?'公告所列报名截止 '+esc(e.end_day):'报名期限待核实')+'</p><p>'+esc(e.audience)+'</p>'+
      e.sources.map(p=>'<a target="_blank" rel="noopener noreferrer" href="'+esc(p.url)+'">'+esc(p.name)+' · 原帖 ↗</a>').join(" · ")+'</article>').join("");
    const channels=data.channels.map(c=>esc(c.name)+" · "+esc(c.status)+(c.checked?" · "+esc(new Date(c.checked*1000).toLocaleTimeString()):"")+
      (c.status==="已连接"?" · 检查 "+Number(c.scanned)+" 条，匹配 "+Number(c.matched)+" 条":"")+
      (c.success && c.status!=="已连接"?" · 上次成功 "+esc(new Date(c.success*1000).toLocaleString()):"")).join("<br>");
    const expanded=host.querySelector("details")?.open;
    const markup=(rows||'<p class="psub">当前筛选下暂无符合条件的赛事线索。</p>')+'<details><summary>采集状态</summary><p class="social-meta">'+channels+'</p></details>';
    if(host.dataset.rendered!==markup){host.innerHTML=markup;host.dataset.rendered=markup;host.querySelector("details").open=!!expanded}
  }catch{if(host.isConnected && revision===socialRequest)host.textContent="暂时无法读取赛事线索，稍后会自动重试。"}
}
document.addEventListener("change",e=>{if(["social-platform","social-category"].includes(e.target.id))loadSocialEvents()});
window.addEventListener("focus",loadSocialEvents);
window.setInterval(loadSocialEvents,5000);
