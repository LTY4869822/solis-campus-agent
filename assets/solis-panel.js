// Conversation-scoped inspector. Files and citations are resolved by the local service.
const panel = {chat:"", page:"overview", id:0, tab:"content", menu:false, data:null, error:""};
const dockPreferences=new Map();
function rememberDock() {
  dockPreferences.set(composerKey(),{open:ui.art,page:panel.page,id:panel.id,tab:panel.tab});
}
function setDockOpen(open) {
  ui.art=open;
  rememberDock();
}
function restoreDock() {
  const saved=dockPreferences.get(composerKey());
  panelReset(ui.chat);
  ui.art=saved?.open??false;
  if(ui.art)Object.assign(panel,{page:saved.page,id:saved.id,tab:saved.tab});
}
function renderDock() {
  if(ui.page!=="home")return;
  const pane=$("#view .inspector");
  if(ui.art && !pane)$("#view").insertAdjacentHTML("beforeend",dockMarkup());
  if(!ui.art && pane)pane.remove();
  document.querySelector('[data-act="art"]').setAttribute("aria-expanded",String(ui.art));
  document.querySelector('[data-act="summary"]').setAttribute("aria-pressed",String(ui.art && panel.page==="overview"));
  if(ui.art)loadDock();
}
function panelReset(chat) {
  Object.assign(panel,{chat,page:"overview",id:0,tab:"content",menu:false,data:null,error:""});
}
function panelButton(action,label,glyph,tail="",id="") {
  return `<button type="button" class="dock-row" data-pane="${action}" data-id="${esc(id)}">${icon(glyph)}<span>${esc(label)}</span>${tail}</button>`;
}
function panelIcon(action,label,glyph) {
  return `<button type="button" class="dock-icon" data-pane="${action}" aria-label="${label}" title="${label}">${icon(glyph)}</button>`;
}
function dockMarkup() {
  if(panel.chat!==ui.chat) panelReset(ui.chat);
  return '<aside class="artifact inspector" aria-label="会话产物区"><section class="dock-card" id="dock-card"></section></aside>';
}
function localDocs() {
  return (current()?.msg || []).flatMap((m,i)=>m.doc&&!m.doc.serverId?[{id:i,name:m.doc.title}]:[]);
}
function dockSource(source) {
  const glyph=source.url?(/^https?:\/\/(?:www\.)?github\.com(?:[/:]|$)/i.test(source.url)?"gitmark":"linkIcon"):"file-text";
  const state=panel.page==="all"?"<small>"+(source.kind==="web_hit"?"搜索摘要":source.consulted?"已读取":source.kind==="link"?"已添加":"已附加")+"</small>":"";
  return panelButton("source",source.name,glyph,state,source.id);
}
function dockProject() {
  const project = s.projects.find(p=>p.id===(current()?.project || ui.project));
  return project?.name || current()?.title || "个人工作台";
}
function dockHead(title,back) {
  return `<div class="dock-head">${back?panelIcon(back,"返回","chevron-left"):""}<strong title="${esc(title)}">${esc(title)}</strong>${back?panelIcon("close","收起产物区","x"):panelIcon("menu","更多操作","dots")}</div>`;
}
function dockRender() {
  const host=$("#dock-card");
  if(!host) return;
  document.querySelector('[data-act="summary"]')?.setAttribute("aria-pressed",String(panel.page==="overview"));
  const data=panel.data || {sources:[],versions:[],tasks:[]};
  const count=data.versions.length+data.tasks.length+localDocs().length;
  if(panel.page==="overview") {
    const menu=panel.menu?'<div class="dock-menu">'+panelButton("refresh","刷新记录","timeline")+panelButton("export","导出会话","file-download")+'</div>':"";
    host.innerHTML=dockHead(dockProject(),"")+menu+
      panelButton("changes","变更","changed",count?`<small>${count}</small>`:"")+
      `<div class="dock-rule"></div><div class="dock-head sources-head"><strong>来源</strong>${panelIcon("add","添加来源","plus")}</div>`+
      data.sources.slice(0,3).map(dockSource).join("")+
      (data.sources.length?"":`<p class="dock-empty">${panel.error||(!panel.data&&ui.chat&&engineState==="ready"?"正在读取来源…":"暂无来源")}</p>`)+
      panelButton("all","查看全部","links",data.sources.length?`<small>${data.sources.length}</small>`:"");
  } else if(panel.page==="all") {
    host.innerHTML=dockHead("全部来源","overview")+data.sources.map(dockSource).join("")+
      (!data.sources.length?'<p class="dock-empty">还没有来源记录。</p>':"")+panelButton("add","添加来源","plus");
  } else if(panel.page==="changes") {
    host.innerHTML=dockHead("变更","overview")+data.versions.map(v=>panelButton("version",v.name,"file-text",
      `<small>${v.baseline?"历史快照":v.previous?"修订":"新增"}</small>`,v.id)).join("")+
      localDocs().map(d=>panelButton("sample",d.name,"file-text","<small>示例</small>",d.id)).join("")+
      data.tasks.map(t=>panelButton("task",t.title,"checklist",`<small>${t.done?"已完成":"待办"}</small>`,t.domain)).join("")+
      (!count?'<p class="dock-empty">这个会话还没有文件或待办变更。</p>':"");
  } else if(panel.page==="sample") {
    const doc=current()?.msg[panel.id]?.doc;
    if(!doc) return;
    host.innerHTML=dockHead(doc.title,"changes")+'<article class="dock-paper">'+doc.sections.map(([h,t])=>`<h3>${esc(h)}</h3><p>${esc(t)}</p>`).join("")+'</article>'+
      `<button class="dock-row" data-act="download" data-id="${panel.id}">${icon("file-download")}下载 Markdown</button>`;
  } else if(panel.page==="source" || panel.page==="version" || panel.page==="file") {
    dockDetail(host);
  }
  if(panel.error && panel.page!=="overview")host.insertAdjacentHTML("beforeend",panelButton("refresh","重新读取","timeline"));
}
async function dockDetail(host) {
  const page=panel.page, id=panel.id, tab=panel.tab, chat=ui.chat;
  const src=page==="source", back=src?"all":"changes";
  const endpoint=src?"sources":page==="file"?"files":"versions";
  host.innerHTML=dockHead(src?"来源详情":"文件详情",back)+'<p class="dock-empty">正在读取…</p>';
  const stillHere=()=>host.isConnected && chat===ui.chat && page===panel.page && id===panel.id && tab===panel.tab;
  try {
    const item=await agentApi("/api/"+endpoint+"/"+Number(id));
    if(!stillHere()) return;
    let body="";
    if(src) {
      const label=item.kind==="social"?"社交平台赛事线索":item.kind==="catalog"?"竞野官网监控记录":item.kind==="web"?"联网检索打开的页面":item.kind==="web_hit"?"联网检索返回的摘要":item.kind==="link"?"手动添加的链接":item.kind==="upload"?"会话附件":"产物版本";
      body=`<div class="dock-meta">${label}</div>`;
      if(item.url)body+=`<a class="dock-row external" target="_blank" rel="noopener noreferrer" href="${esc(item.url)}">${icon("arrow-up-right")}<span>${esc(item.url)}</span></a>`;
      if(item.content)body+=`<pre class="dock-text">${esc(item.content)}</pre>`;
      body+='<div class="dock-rule"></div><strong class="dock-label">读取记录</strong>';
      body+=item.reads.length?item.reads.map(r=>`<p class="dock-note">${esc(r.prompt||"执行任务")}</p>`).join(""):'<p class="dock-empty">尚无 Agent 读取记录。</p>';
    } else {
      if(page==="version" && !item.baseline)body+=`<div class="dock-tabs"><button data-pane="content" aria-pressed="${tab==="content"}">内容</button><button data-pane="diff" aria-pressed="${tab==="diff"}">变更对比</button></div>`;
      body+=tab==="diff" && page==="version" && !item.baseline?
        `<pre class="dock-text diff">${item.diff?item.diff.split("\n").map(l=>`<span class="${l.startsWith("+")?"plusline":l.startsWith("-")?"minusline":""}">${esc(l)}</span>`).join("\n"):"两版内容相同。"}</pre>`:
        `<pre class="dock-text" data-inspected-file="${id}">${esc(item.content)}</pre>`;
      body+=`<a class="dock-row external" href="${endpoint==="versions"?inspectorOrigin:""}/api/${endpoint}/${id}?download=1" download>${icon("file-download")}下载文件</a>`;
    }
    if(ui.project && (!src || ["upload","link","catalog","project"].includes(item.kind)))
      body+='<button class="dock-row" data-act="shareMaterial">'+icon("folders")+'保存到项目资料</button>';
    host.innerHTML=dockHead(item.name,back)+body;
  } catch {
    if(stillHere())host.innerHTML=dockHead("读取失败",back)+panelButton("refresh","重新读取","timeline");
  }
}
async function loadDock(force=false) {
  const host=$("#dock-card");
  if(!host) return;
  if(panel.chat!==ui.chat)panelReset(ui.chat);
  dockRender();
  if(!ui.chat||engineState==="offline"||engineState==="checking"||(!force&&panel.data))return;
  const chat=ui.chat, request=++dockRequest;
  try {
    const data=await agentApi("/api/chats/"+encodeURIComponent(chat)+"/panel");
    if(chat!==ui.chat||request!==dockRequest)return;
    panel.data=data;panel.error="";
  } catch {
    if(chat!==ui.chat||request!==dockRequest)return;
    panel.error="会话记录读取失败，可在更多操作中重试。";
  }
  if(["overview","changes","all"].includes(panel.page))dockRender();
}
let dockRequest=0;
function openMessageFile(index) {
  const doc=current()?.msg[index]?.doc;
  if(!doc)return;
  if(panel.chat!==ui.chat)panelReset(ui.chat);
  Object.assign(panel,{page:doc.serverId?"file":"sample",id:doc.serverId||index,tab:"content",menu:false});
  setDockOpen(true);renderDock();
}
function addSourceDialog() {
  const chat=ui.chat, project=ui.project, key=composerKey();
  modal("添加来源",`<form id="dock-source-form"><label class="field">网页链接<input name="url" type="url" required maxlength="2048" placeholder="https://…"></label><label class="field">资料摘录（可选）<textarea name="note" maxlength="8000" rows="4" placeholder="粘贴希望 Agent 参考的段落"></textarea></label><p class="psub">Agent 可读取保存的链接与摘录。</p><div class="actions"><button type="button" class="pill" data-act="close">取消</button><button class="primary">添加</button></div></form>`);
  $("#dock-source-form").onsubmit=async e=>{
    e.preventDefault();e.stopPropagation();
    if(ui.chat!==chat)return;
    const form=e.currentTarget, submit=form.querySelector(".primary");submit.disabled=true;
    const values=new FormData(form), target=chat||uid();
    try {
      await agentApi("/api/chats/"+encodeURIComponent(target)+"/sources",{url:String(values.get("url")).trim(),note:String(values.get("note")).trim()});
      const active=ui.page==="home" && composerKey()===key && form.isConnected && $("#dialog").open;
      if(!chat) {
        s.chats.unshift({id:target,title:"新会话",project,pin:false,msg:[],hasSources:true});
        if(active)activateCreatedChat(target);
      } else {
        const conversation=s.chats.find(c=>c.id===chat);
        if(conversation)conversation.hasSources=true;
      }
      save();drawRail();
      if(active){$("#dialog").close();panel.page="overview";panel.data=null;renderDock();toast("已添加到会话来源")}
    } catch(err){toast(err.message);submit.disabled=false}
  };
}
function exportConversation() {
  const chat=current();
  if(!chat){toast("当前会话还没有内容");return}
  const text=["# "+chat.title,...chat.msg.map(m=>(m.role==="user"?"## 我":"## 序光")+"\n\n"+m.text+(m.doc?"\n\n产物 · "+m.doc.title:""))].join("\n\n");
  const url=URL.createObjectURL(new Blob([text],{type:"text/markdown;charset=utf-8"}));
  const a=document.createElement("a");a.download=chat.title+".md";a.href=url;a.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}
document.addEventListener("click",e=>{
  const button=e.target.closest("[data-pane]");if(!button)return;
  const action=button.dataset.pane, id=button.dataset.id;
  if(action==="close"){setDockOpen(false);renderDock();document.querySelector('[data-act="art"]')?.focus();return}
  if(action==="add"){addSourceDialog();return}
  if(action==="export"){panel.menu=false;exportConversation()}
  else if(action==="refresh"){panel.data=null;panel.menu=false;loadDock(true);return}
  else if(action==="menu"){panel.menu=!panel.menu}
  else if(action==="task"){ui.page="space";ui.domain=id;ui.contestOpen=false;render();return}
  else if(action==="content"||action==="diff"){panel.tab=action}
  else {Object.assign(panel,{page:action,id:Number(id)||0,tab:action==="version"?"diff":"content",menu:false})}
  dockRender();
});
