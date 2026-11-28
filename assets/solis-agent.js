// The UI state lives in solis.html. Only a loopback Solis server can execute runs.
let engineState = "checking";
let modelConfig = {provider:"codex", endpoint:"", model:"", hasKey:false};
let inspectorOrigin = "";
const drafts = new Map();
const watchedRuns = new Set();

function composerKey(chat=ui.chat,project=ui.project) {
  return chat ? "chat:"+chat : "new:"+project;
}

function composerDraft() {
  const key=composerKey();
  if (!drafts.has(key)) drafts.set(key,{text:readDraft(key),attachment:null,reading:"",revision:0});
  return drafts.get(key);
}

function readDraft(key){
  try{return localStorage.getItem("solis.draft."+key)||""}catch{return ""}
}
function storeDraft(key=composerKey(),text=composerDraft().text){
  try{if(text)localStorage.setItem("solis.draft."+key,text);else localStorage.removeItem("solis.draft."+key)}catch{}
}

function canSend(draft) {
  return engineState==="ready" && !pendingMessage(current()) && !draft.reading && !!(draft.text.trim() || draft.attachment);
}

function activateCreatedChat(id) {
  const from=composerKey(), to=composerKey(id);
  if (drafts.has(from)) {drafts.set(to,drafts.get(from));storeDraft(to,drafts.get(from).text);storeDraft(from,"");drafts.delete(from)}
  if (dockPreferences.has(from)) {dockPreferences.set(to,dockPreferences.get(from));dockPreferences.delete(from)}
  ui.chat=id;
  panelReset(id);
}

async function agentApi(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-Solis-Request": "1"},
    body: JSON.stringify(body),
  };
  const inspectorPath = /^\/api\/(chats\/|versions\/|sources\/)/.test(path);
  const response = await fetch((inspectorPath?inspectorOrigin:"")+path, {...options, credentials:"include", cache: "no-store", signal: AbortSignal.timeout(20000)});
  const value = await response.json();
  if (!response.ok) {
    const error = new Error(value.error || "本机服务暂时无法处理请求");
    error.status = response.status;
    throw error;
  }
  return value;
}

function connectionLabel() {
  const custom = modelConfig.provider === "compatible";
  return {checking:"正在连接执行器", ready:custom ? "Pydantic AI · "+modelConfig.model : "Codex · 本机执行器",
    missing:custom ? "请检查模型设置与密钥" : "本机缺少 Codex CLI，可选择其他模型",
    offline:"执行器未连接"}[engineState];
}

function modelForm() {
  const custom = modelConfig.provider === "compatible";
  return `<form id="modelForm" class="card formcard"><h2>模型设置</h2>
    <div class="fieldgrid"><label class="field">执行器<select name="provider" aria-label="执行器">
    <option value="codex" ${custom?"":"selected"}>Codex CLI</option>
    <option value="compatible" ${custom?"selected":""}>Pydantic AI · 自定义模型</option></select></label>
    <label class="field">默认模式<select name="model" aria-label="默认模式">${options(models,s.model)}</select></label></div>
    <fieldset id="endpointFields" class="endpoint-fields" ${custom?"":"hidden disabled"}>
    <label class="field">接口地址<input name="endpoint" type="url" required placeholder="例如 https://api.deepseek.com/v1" value="${esc(modelConfig.endpoint)}"></label>
    <label class="field">模型 ID<input name="modelId" required placeholder="服务端提供的模型名称" maxlength="180" value="${esc(modelConfig.model)}"></label>
    <label class="field">API 密钥<input name="apiKey" type="password" autocomplete="off" placeholder="${modelConfig.hasKey?"此接口已设置，留空可沿用":"本机无鉴权接口可留空"}"></label>
    <p class="psub">支持带工具调用的 Chat Completions 接口，包括本机模型服务。任务内容和选用的资料将发给此地址。密钥仅在服务运行期间保留。</p></fieldset>
    <p class="psub" id="engineHelp">${modelHelp(custom)}</p>
    <p class="run-caution" role="status" id="modelFeedback"></p><button class="primary">保存设置</button></form>`;
}

function modelHelp(custom) {
  return custom ? "模式控制每次任务的模型调用上限。支持校园工具和 Devpost 赛事查询。" :
    "使用本机已登录的 Codex 账户。模式控制推理强度，支持实时网页检索。";
}

document.addEventListener("change", e => {
  if (!e.target.matches("#modelForm select[name=provider]")) return;
  const custom=e.target.value==="compatible", fields=$("#endpointFields");
  fields.hidden=fields.disabled=!custom;
  $("#engineHelp").textContent=modelHelp(custom);
});

async function saveModelForm(form, data) {
  const button=form.querySelector("button.primary");
  button.disabled=true;
  const feedback=form.querySelector("#modelFeedback");
  try {
    await agentApi("/api/model",{provider:data.get("provider"),endpoint:data.get("endpoint")||"",
      model:data.get("modelId")||"", key:data.get("apiKey")||""});
    s.model=data.get("model"); save();
    await bootstrapAgent();
    toast("已保存模型设置");
  } catch(error) {
    feedback.textContent=error.message; button.disabled=false;
  }
}

function pendingMessage(chat) {
  return chat?.msg.find(m => m.run && ["sending","running","stopping"].includes(m.state));
}

function demoReplyKind(chat, index) {
  const message = chat.msg[index];
  if (message?.role !== "agent" || message.run) return "";
  if (index === 1 && chat.q && chat.msg[0].text === chat.q && message.text === chat.a) return "seed";
  if (message.text === "消息已保存在本机会话中。输入「复习计划」「竞赛分工」或「修改简历」可以体验对应的示例产物。") return "unsent";
  if (message.text === "已在此会话中记录附件名称。真实文件解析将在接入 Agent 后启用。") return "preview";
  if (message.doc && message.text === "这是本地交互示例。已生成《" + message.doc.title + "》，可以在右侧预览并下载。") return "preview";
  return "";
}

function restoreDemoQuestion(id) {
  const chat = current();
  const index = Number(id);
  if (!chat || demoReplyKind(chat, index) !== "unsent" || chat.msg[index - 1]?.role !== "user") return;
  const question = chat.msg[index - 1].text;
  const draft=composerDraft();
  if (draft.text && draft.text !== question) {
    toast("输入框里还有草稿，请先处理草稿。");
    return;
  }
  const input = $("#prompt");
  input.value = question;
  input.dispatchEvent(new Event("input", {bubbles:true}));
  input.focus();
}

function taskStatus(message, question="") {
  if (!message.run) return "";
  const active = ["sending","running","stopping"].includes(message.state);
  const steps=message.steps || [];
  const visible=steps.length>1?steps.filter(step=>step.kind!=="connection"):steps;
  const names={active:"进行中",done:"完成",failed:"失败",interrupted:"已中断",unconfirmed:"未取得结果"};
  let rows=visible.map(step=>"<li>"+esc(step.label)+"<small>"+esc(names[step.state]||"")+"</small></li>");
  if(!rows.length)rows=(message.events||[]).map(text=>"<li>"+esc(text)+"</li>");
  const details=rows.length?'<details class="runlog"><summary>执行过程 · '+rows.length+'</summary><ol>'+rows.join("")+'</ol></details>':"";
  const unverified=message.state==="completed"&&!message.steps?.length&&/最近|近期|最新/.test(question)&&/查|搜|黑客松|竞赛|招聘/.test(question);
  const caution=message.state==="partial"?'<p class="run-caution">来源核验未完成</p>':
    unverified?'<p class="run-caution">历史答复未留存联网核验记录，请重新查询以确认日期和资格。</p>':"";
  const stop = active && message.state !== "stopping" && message.state !== "sending" ?
    '<button class="pill" type="button" data-act="stopRun" data-id="' + esc(message.run) + '">停止执行</button>' : "";
  return '<div class="runblock" data-run="' + esc(message.run) + '">' +
    (active ? '<span class="progressline" role="status">' + esc(message.network || (message.state==="stopping" ?
      "正在停止…" : visible.at(-1)?.label || (message.events || []).at(-1) || "正在连接执行器…")) + '</span>' : "") +
    stop + details + caution + '</div>';
}

function contextFor(chat) {
  const profile=Object.fromEntries(Object.entries({name:s.name,major:s.major,year:s.year,goal:s.target}).filter(([,v])=>v?.trim()));
  const history = chat.msg.filter((message, index) =>
    !demoReplyKind(chat, message.role === "user" ? index + 1 : index));
  return {
    profile:Object.keys(profile).length?profile:null,
    projectId:chat.project||"",
    recentCompetitions:s.remember?s.memories.filter(m=>m.eventId).slice(0,20).reverse().map(m=>({id:m.eventId,name:m.eventName,at:m.visited})):[],
    project:s.projects.find(p=>p.id===chat.project)?.name || "",
    memoryEnabled:s.remember===true,
    memories:s.remember?s.memories.filter(m=>m.when!=="示例记录").slice(0,20).map(m=>m.text):[],
    recentConversation:history.slice(-12).map(m=>({role:m.role,text:m.text.slice(0,3500),file:m.doc?.title || ""})),
    dashboardNote:"学习与就业概览使用示例数据。竞赛空间读取竞野目录、报名依据及参赛计划，可用 search_competitions 查询。真实序光待办通过 list_tasks 获取。",
  };
}

function refreshChat(chat) {
  if (ui.page==="home" && ui.chat===chat.id) {
    const focus = document.activeElement?.id==="prompt";
    render();
    endScroll();
    if (focus) $("#prompt")?.focus();
  } else {
    drawRail();
  }
}

async function loadSavedMemories() {
  const list=$("#savedMemories");
  if (!list) return;
  try {
    const rows=await agentApi("/api/memories");
    list.innerHTML=rows.length?rows.map(row=>`<div class="memoryrow">${icon("brain")}${esc(row.text)}<small>主动记住</small>${ctl("forgetSaved","移除这条记忆","trash",`data-id="${Number(row.id)}"`)}</div>`).join(""):"";
  } catch {list.textContent="暂时无法读取已保存的记忆。"}
}

async function forgetSaved(id) {
  try {await agentApi("/api/memories/"+Number(id)+"/forget",{}); await loadSavedMemories()}
  catch(error) {toast(error.message)}
}

async function send() {
  const draft = composerDraft();
  if (draft.reading) return;
  const text = draft.text.trim();
  const attachment = draft.attachment;
  if (!text && !attachment) return;
  if (engineState!=="ready") {toast("请在「我的 → 模型设置」检查执行器"); return}
  if (pendingMessage(current())) {toast("当前会话的任务仍在执行"); return}
  const prompt = text || "请读取并概括附件。";
  let chat = current();
  if (!chat) {
    chat={id:uid(),title:prompt.slice(0,24),project:ui.project,pin:false,msg:[]};
    s.chats.unshift(chat);
    activateCreatedChat(chat.id);
  }
  const requestId=uid();
  if (!chat.msg.length && chat.title==="新会话") chat.title=prompt.slice(0,24);
  const payload={id:requestId,chat:chat.id,prompt,attachment,mode:s.model,context:contextFor(chat)};
  const message={role:"agent",run:requestId,state:"sending",text:"",events:[]};
  chat.msg.push({role:"user",text:prompt+(attachment?"\n附件 · "+attachment.name:"")},message);
  chat.updatedAt=Date.now();
  draft.text=""; clearUpload();
  save(); refreshChat(chat);
  try {
    await agentApi("/api/runs",payload);
    if(readDraft("chat:"+chat.id)===text || !draft.text)storeDraft("chat:"+chat.id,draft.text);
    message.state="running";
    save(); refreshChat(chat);
    watch(chat,message);
  } catch(error) {
    // A dropped response can still mean that the server accepted the run.
    if (!error.status) {
      message.state="running";
      save(); watch(chat,message); return;
    }
    if(!draft.text){draft.text=text;draft.attachment=attachment;storeDraft("chat:"+chat.id,text)}
    message.state="failed"; message.text="任务未启动。"+error.message;
    save(); refreshChat(chat);
  }
}

async function watch(chat,message) {
  if (watchedRuns.has(message.run)) return;
  watchedRuns.add(message.run);
  let delay=0;
  try {
    while (true) {
      if (delay) await new Promise(resolve=>setTimeout(resolve,delay));
      let result;
      try {
        result=await agentApi("/api/runs/"+encodeURIComponent(message.run));
        delete message.network; delay=1300;
      } catch(error) {
        if (error.status===404 || error.status===401) {
          message.state="failed"; message.text="当前本机工作区没有这次执行记录，请重新发送。";
          save(); refreshChat(chat); return;
        }
        message.network="连接中断，正在重新读取任务状态…"; delay=5000;
        const line=document.querySelector('[data-run="'+CSS.escape(message.run)+'"] .progressline');
        if(line)line.textContent=message.network;
        continue;
      }
      const newEvents=message.events?.length!==result.events.length;
      const stepsChanged=JSON.stringify(message.steps)!==JSON.stringify(result.steps);
      message.state=result.status; message.events=result.events; message.steps=result.steps;
      if((newEvents||stepsChanged) && panel.chat===chat.id){
        panel.data=null;
        if(ui.art && ui.chat===chat.id && ["overview","changes","all"].includes(panel.page))loadDock(true);
      }
      if (["running","stopping"].includes(result.status)) {
        const block=document.querySelector('[data-run="'+CSS.escape(message.run)+'"]');
        if (block) {
          const open=block.querySelector("details")?.open;
          block.outerHTML=taskStatus(message);
          if(open) document.querySelector('[data-run="'+CSS.escape(message.run)+'"] details')?.setAttribute("open","");
        }
        continue;
      }
      message.text=result.reply;
      const index=chat.msg.indexOf(message);
      result.files.forEach((file,i)=>{
        const doc={title:file.name,serverId:file.id};
        if(i===0) message.doc=doc;
        else chat.msg.splice(index+i,0,{role:"agent",text:"",doc});
      });
      if(result.files.length) logMemory("在「"+chat.title+"」中生成了"+result.files.map(f=>f.name).join("、"));
      if(panel.chat===chat.id)panel.data=null;
      if(ui.chat===chat.id && result.files.length && !ui.art && !dockPreferences.has(composerKey())) {
        panelReset(chat.id);setDockOpen(true);
      }
      save();refreshChat(chat);
      if(ui.page==="space") loadTasks();
      return;
    }
  } finally {watchedRuns.delete(message.run)}
}

async function stopRun(id) {
  try {await agentApi("/api/runs/"+encodeURIComponent(id)+"/stop",{})}
  catch(e){toast(e.message)}
}

function clearUpload() {
  const draft=composerDraft();
  draft.revision++; draft.reading=""; draft.attachment=null;
}
async function readUpload(file) {
  const draft=composerDraft();
  const documentFile=/\.(docx|pdf)$/i.test(file.name);
  if(documentFile ? file.size>4*1024*1024 : (file.size>512*1024 || !/\.(txt|md|csv|json|ics)$/i.test(file.name))) {
    toast("Word、文字 PDF 上限 4 MB，CSV 与文本文件上限 512 KB"); return;
  }
  const revision=++draft.revision;
  draft.reading=file.name;
  const visible=()=>ui.page==="home" && draft===composerDraft();
  render();
  try {
    let text;
    if(documentFile) {
      const url=await new Promise((resolve,reject)=>{
        const reader=new FileReader();
        reader.onload=()=>resolve(reader.result);
        reader.onerror=()=>reject(new Error("文档读取失败"));
        reader.readAsDataURL(file);
      });
      text=(await agentApi("/api/attachment",{name:file.name,base64:url.split(",")[1]})).text;
    } else {
      text=new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());
    }
    if(revision===draft.revision)draft.attachment={name:file.name,text};
  } catch(error) {
    if(revision===draft.revision && visible())toast(documentFile?error.message:"附件无法读取，请保存为 UTF-8 编码后重试");
  } finally {
    if(revision===draft.revision){
      draft.reading="";
      if(visible()){render();$("#prompt")?.focus()}
    }
  }
}

async function loadTasks() {
  const node=document.querySelector("#liveTasks");
  if (!node || !/^https?:$/.test(location.protocol)) return;
  try {
    const tasks=await agentApi("/api/tasks/"+ui.domain);
    node.innerHTML='<h2>我的执行待办</h2>'+(tasks.length?tasks.map(t=>
      '<label class="memoryrow"><input type="checkbox" data-task="'+t.id+'" '+(t.done?"checked":"")+'>'+
      esc(t.title)+(t.event_id?' · '+esc(competitionEvents.get(t.event_id)?.name||t.event_id):'')+
      (t.due_at?' · 截止 '+esc(new Date(t.due_at).toLocaleString()):'')+
      (t.remind_at?' · 提醒 '+esc(new Date(t.remind_at).toLocaleString()):'')+'</label>'+
      (t.due_at||t.remind_at?'<a class="psub" href="/api/tasks/'+Number(t.id)+'/calendar" download>导入系统日历</a>':'')).join(""):'<p class="psub">在聊天中让序光添加待办，即可在这里查看和勾选。</p>');
  } catch {node.textContent="暂时无法读取待办"}
}

async function showProjectMaterials(project){
  try{
    const path="/api/projects/"+encodeURIComponent(project)+"/materials";
    const list=await agentApi(path);
    modal("项目资料",list.length?list.map(r=>'<div class="memoryrow">'+esc(r.name)+'<button class="pill" data-remove-material="'+Number(r.id)+'">移除</button></div>').join(""):
      '<p>在项目聊天的附件或文件详情中选择「保存到项目资料」，其他项目内聊天即可引用。</p>');
    document.querySelectorAll("[data-remove-material]").forEach(b=>b.onclick=async()=>{
      try{await agentApi(path,{remove:Number(b.dataset.removeMaterial)});showProjectMaterials(project)}catch(err){toast(err.message)}
    });
  }catch(err){toast(err.message)}
}

async function checkReminders(){
  if(document.hidden || !/^https?:$/.test(location.protocol))return;
  try{
    const rows=await agentApi("/api/reminders");
    let box=document.querySelector("#active-reminders");
    if(!rows.length){box?.remove();return}
    if(!box){box=document.createElement("aside");box.id="active-reminders";box.className="card";box.setAttribute("aria-live","polite");document.body.append(box)}
    box.innerHTML=rows.map(r=>'<div class="memoryrow">到时提醒 · '+esc(r.title)+' <button class="pill" data-act="dismissReminder" data-id="'+Number(r.id)+'">知道了</button></div>').join("");
  }catch{}
}
window.addEventListener("focus",checkReminders);
window.setInterval(checkReminders,15000);

document.addEventListener("change", async event => {
  const input=event.target.closest("input[data-task]");
  if (!input) return;
  input.disabled=true;
  try {await agentApi("/api/tasks/"+Number(input.dataset.task),{done:input.checked})}
  catch(error){input.checked=!input.checked;toast(error.message)}
  finally {input.disabled=false}
});

async function bootstrapAgent() {
  try {
    if(!/^https?:$/.test(location.protocol)) throw Error();
    const agent=await agentApi("/api/agent");
    modelConfig=agent.config || {provider:"codex",endpoint:"",model:"",hasKey:false};
    if (!agent.inspector && location.origin==="http://127.0.0.1:8793") inspectorOrigin="http://127.0.0.1:8794";
    engineState=agent.installed?"ready":"missing";
    checkReminders();
  } catch {engineState="offline"}
  render();
  if (engineState!=="offline") {
    for (const chat of s.chats) {
      const pending=pendingMessage(chat);
      if (pending) watch(chat,pending);
    }
  }
}
