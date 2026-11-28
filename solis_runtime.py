"""Project public Codex JSONL items into user-visible progress and source evidence."""

import queue
import re
import threading
import time
import json
import io
import zipfile
from collections import Counter
from urllib.parse import urlsplit

from solis_store import database, register_source


TOOL_LABELS = {"read_context":"读取会话上下文","list_files":"列出资料","read_file":"读取文件",
               "summarize_csv":"统计 CSV","write_artifact":"生成文件","list_tasks":"查看待办",
               "add_tasks":"添加待办","find_hackathons":"核对 Devpost 黑客松活动页",
               "remember_preference":"保存学生指定的记忆","search_competitions":"查询竞野赛事与报名记录",
               "join_competition":"加入竞野参赛计划","search_social_events":"查询社交平台赛事线索"}


def offline_request(prompt):
    return bool(re.search(r"不要联网|不用联网|禁止联网|仅用附件|只看附件|不要搜索|do not (?:browse|search)|offline only", prompt, re.I))


def needs_live_sources(prompt, attachment=False):
    if offline_request(prompt):
        return False
    if re.search(r"联网查|上网查|搜索网页|查官网|上网搜|search the web", prompt, re.I):
        return True
    return bool(re.search(r"最近|近期|最新|目前|还在报名|正在开放|这周|本周|下周|这个月|现在有哪些|upcoming|latest",prompt,re.I)
                and re.search(r"查|搜|推荐|有哪些|有什么|活动|黑客松|竞赛|招聘|岗位|政策|hackathon|deadline",prompt,re.I))


def action_gaps(run,prompt):
    clauses=[c for c in re.split(r"[，。；;！!？?\n]",prompt) if not re.search(r"不要|不必|不用|如何|怎么|是否|如果",c)]
    join=any(re.search(r"(?:把|帮我|请|给我|^加入).{0,35}加入(?:我的)?(?:参赛|比赛|竞赛)?计划|^加入(?:我的)?参赛计划",c) for c in clauses)
    reminder=any(re.search(r"提醒我|设置.{0,5}提醒|给我.{0,6}提醒",c) for c in clauses)
    gaps=[]
    if join or reminder:
        with database() as db:
            if join and not db.execute("SELECT 1 FROM joined_event WHERE run=?",(run,)).fetchone():
                gaps.append("已确认的竞野参赛计划")
            if reminder and not db.execute("""SELECT 1 FROM task_receipt a JOIN task t ON t.id=a.task
                WHERE a.run=? AND t.remind_at<>''""",(run,)).fetchone():
                gaps.append("带触发时间的提醒")
    return gaps


def delivery_gaps(run, prompt):
    """Check explicit format requests against artifacts actually committed by this run."""
    formats = Counter()
    names = set()
    aliases = {"Word":"docx","Excel":"xlsx","Markdown":"md","PDF":"pdf","PPT":"pptx","PowerPoint":"pptx",
               "电子表格":"xlsx","工作簿":"xlsx","日历文件":"ics"}
    numbers = {"一":1,"两":2,"二":2,"三":3,"四":4,"五":5}
    for clause in re.split(r"[，。；;！!？?\n]", prompt):
        if re.search(r"(?:不要|不用|无需|不必|如何|怎么|怎样).{0,15}(?:生成|导出|另存为|保存为|输出为|下载|制作)", clause):
            continue
        if re.match(r"\s*(?:我)?不(?:想要|需要|要)\s*(?:[一两二三四五\d]+[份个本张])?\s*(?:Word|Excel|PDF|PPT|Markdown|电子表格|工作簿|日历文件)",clause,re.I):
            continue
        verb = re.search(r"生成|导出|另存为|保存为|输出|写入文件|下载|整理成|做成|给我|制作|写一份|做一份|(?:需要|想要|要)(?=[一两二三四五\d]+[份个本张])|create|export|save as",clause,re.I)
        if not verb:
            continue
        wanted = re.split(r"数据来自|输入文件|数据来源|基于附件",clause[verb.start():])[0]
        explicit = re.findall(r"(?:^|[\s、\x60《“\(])([A-Za-z0-9_-][\w.-]*\.(xlsx|docx|md|csv|json|txt|ics|pdf|pptx))\b",wanted,re.I|re.ASCII)
        for filename,ext in explicit:
            names.add(filename.lower())
            formats[ext.lower()]=max(1,formats[ext.lower()])
        for ext in re.findall(r"\.(xlsx|docx|md|csv|json|txt|ics|pdf|pptx)\b",wanted,re.I|re.ASCII):
            formats[ext.lower()]=max(1,formats[ext.lower()])
        for alias,ext in aliases.items():
            if re.search(re.escape(alias),wanted,re.I):
                count=re.search(r"([一两二三四五]|\d+)\s*(?:份|个|本|张)\s*(?:可下载的\s*)?"+alias,wanted,re.I)
                n=(numbers.get(count[1]) or int(count[1])) if count else 1
                formats[ext]=max(n,formats[ext])
    actions=action_gaps(run,prompt)
    if not formats:
        return actions
    with database() as db:
        files=set()
        for row in db.execute("SELECT name,content,body FROM artifact WHERE run=?",(run,)):
            name=row["name"].lower()
            if not row["content"].strip():
                continue
            if name.endswith((".docx",".xlsx")):
                try:
                    with zipfile.ZipFile(io.BytesIO(row["body"] or b"")) as z:
                        z.getinfo("word/document.xml" if name.endswith(".docx") else "xl/workbook.xml")
                except (KeyError,zipfile.BadZipFile):
                    continue
            files.add(name)
    counts=Counter(name.rsplit(".",1)[-1] for name in files)
    gaps=["."+ext+" 文件" for ext,n in formats.items() if counts[ext]<n]
    return actions+gaps+[name for name in sorted(names-files) if counts[name.rsplit(".",1)[-1]]>=formats[name.rsplit(".",1)[-1]]]


def public_url(value):
    if not isinstance(value,str) or len(value)>4096 or re.search(r'[\s<>\\]',value):
        return False
    try:
        parsed=urlsplit(value)
        return parsed.scheme in ("https","http") and bool(parsed.hostname) and not parsed.username and not parsed.password
    except ValueError:
        return False


def step(db, run, item, kind, label, state):
    db.execute("""INSERT INTO run_step(run,item,kind,label,state,ended)
        VALUES(?,?,?,?,?,CASE WHEN ?='active' THEN NULL ELSE unixepoch() END)
        ON CONFLICT(run,item) DO UPDATE SET label=excluded.label,state=excluded.state,ended=excluded.ended""",
        (run,item,kind,label[:1600],state,state))


def record_search(db, run, item, finished):
    action=item.get("action") or {}
    results=item.get("results") or []
    accepted=[r for r in results if isinstance(r,dict) and r.get("type")=="text_result" and public_url(r.get("url"))]
    query=" / ".join(q for q in action.get("queries",[]) if isinstance(q,str)) or item.get("query","")
    label=("搜索网页 · "+query[:240]) if query else "调用网页检索"
    state="active"
    if finished:
        state="done" if accepted else "unconfirmed"
        scope=db.execute("SELECT owner,chat FROM run WHERE id=?",(run,)).fetchone()
        for result in accepted:
            ref=result.get("ref_id") or result["url"]
            opened=action.get("type") in ("open_page","find_in_page") or bool(re.fullmatch(r"turn\d+(?:view|fetch)\d+",ref))
            url=result["url"]
            title=result.get("title") or urlsplit(url).netloc
            snippet=(result.get("snippet") or "")[:1200]
            db.execute("""INSERT OR REPLACE INTO web_result(run,ref,url,title,snippet,opened)
                VALUES(?,?,?,?,?,?)""",(run,ref,url,title,snippet,int(opened)))
            if opened:
                sid=register_source(db,scope,"web",url,title,snippet)
                db.execute("INSERT OR IGNORE INTO source_read(run,source) VALUES(?,?)",(run,sid))
                label="打开网页 · "+title
        if not accepted:
            label+="（未取得可追溯的网页结果）"
        elif not label.startswith("打开网页"):
            label+="（"+str(len(accepted))+" 条结果）"
    step(db,run,item["id"],"web_search",label,state)


def review_evidence(run, reply, required):
    with database(True) as db:
        rows=list(db.execute("SELECT * FROM web_result WHERE run=? ORDER BY opened DESC,rowid",(run,)))
        refs={r["ref"]:r for r in rows}
        def replace_ref(match):
            found=[refs[k] for k in match.group(1).split("") if k in refs]
            return " ".join("["+r["title"].replace("]","")+"]("+r["url"]+")" for r in found)
        reply=re.sub(r"cite([^]+)",replace_ref,reply)
        facts=db.execute("SELECT name,kind,record FROM deadline_fact WHERE run=? ORDER BY event,kind",(run,)).fetchall()
        prompt=db.execute("SELECT json_extract(input,'$.prompt') FROM run WHERE id=?",(run,)).fetchone()
        # Publish dates from the observed rows. Two groups frequently share the very same notice URL.
        deadline_question = prompt and re.search(r"截止|哪天.*报名|报名.*(?:日期|时间)|deadline",prompt[0] or "",re.I)
        date_claim = re.search(r"\d{1,2}\s*[月/-]\s*\d{1,2}|(?:今天|明天|本周|下周).{0,5}截止",reply)
        if facts and (deadline_question or date_claim):
            lines=[]
            for f in facts:
                d=json.loads(f["record"])
                label=d.get("label") or ("作品提交" if f["kind"]=="delivery" else "报名")
                stamp=(d.get("instant") or d["day"]).replace("T"," ")
                state="已核验" if d.get("confirmed") else "待复核"
                date_link=f'[{stamp}](solis-source:{d["sourceId"]})' if d.get("sourceId") else stamp
                verified=(d.get("verified") or "")[:10]
                lines.append(f'- {f["name"]} · {d.get("edition") or d.get("scope") or ""} · {label}：{date_link}（{state} {verified}）。[公告依据]({d["url"]})')
            # Preserve completed side effects independently of the model's prose.
            actions=[f'已加入参赛计划：{r[0]}' for r in db.execute("SELECT name FROM joined_event WHERE run=?",(run,))]
            actions.extend(f'已保存待办：{r[0]}' for r in db.execute("SELECT title FROM task WHERE run=?",(run,)))
            actions.extend(f'已生成文件：{r[0]}' for r in db.execute("SELECT name FROM artifact WHERE run=?",(run,)))
            # Retain planning advice which does not itself assert a date or registration status.
            advice=[p for p in reply.split("\n\n") if not p.rstrip().endswith(("：",":")) and not re.search(
                r"\d{1,2}\s*[月/-]\s*\d{1,2}|截止|报名|截至|今天|明天|本周|下周|deadline|https?://|[|]|已(?:成功)?(?:加入|写入|生成|保存|创建|添加)",p,re.I)]
            reply="\n".join(lines)+"\n\n"+"\n".join(actions+advice)
            reply=reply.strip()
        links=set(re.findall(r"\[[^\]\n]*\]\((https?://[^\s)]+)\)",reply))
        opened={r["url"] for r in rows if r["opened"] or r["ref"].startswith("catalog:")}
        # Stale observations can only appear in the deterministic table explicitly marked pending.
        if facts and (deadline_question or date_claim):
            opened.update(json.loads(f["record"])["url"] for f in facts)
        if not deadline_question and not re.search(r"官网|官方核实",prompt[0] or "" if prompt else ""):
            opened.update(r["url"] for r in rows if r["ref"].startswith("social:"))
        def canonical(link):
            return link.split("#",1)[0].rstrip("/")
        verified={canonical(url) for url in opened}
        if required and (not links or any(canonical(url) not in verified for url in links)):
            if not rows:
                return "本次没有取得可核验的网页来源，暂时无法确认当前的信息或截止日期。", False
            return ("本次检索找到了相关页面，答复中的具体信息尚未完成来源核对。请以页面公告为准。\n\n"+
                    "\n".join("- ["+r["title"].replace("]","")+"]("+r["url"]+")" for r in rows[:3])), False
        scope=db.execute("SELECT owner,chat FROM run WHERE id=?",(run,)).fetchone()
        for r in rows:
            if r["url"] in links and r["url"] not in opened:
                register_source(db,scope,"web_hit",r["url"],r["title"],r["snippet"])
    return reply, True


def evidenced_reply(run, reply, required):
    return review_evidence(run, reply, required)[0]


def check_document_dates(db,run,content):
    """Catch group/date transpositions in written deliverables while the model can still correct them."""
    groups={}
    for row in db.execute("SELECT record FROM deadline_fact WHERE run=? AND kind LIKE 'registration-%'",(run,)):
        fact=json.loads(row["record"])
        if not fact.get("confirmed"): continue
        for label in re.split(r"[、，,/及和与]",fact.get("label","")):
            label=label.strip()
            if len(label)>1: groups.setdefault(label,set()).add(fact["day"])
    if not groups:return
    labels="|".join(re.escape(s) for s in sorted(groups,key=len,reverse=True))
    for clause in re.split(r"[\n。；;]",content):
        for match in re.finditer(labels,clause):
            tail=clause[match.end():]
            next_group=re.search(labels,tail)
            if next_group:tail=tail[:next_group.start()]
            if re.search(r"提醒|复习|开赛|开始|核验",tail[:12]) and not re.search(r"截止",tail[:12]):continue
            found=re.match(r"[\s组：:、|*（）()，,为的报名提交至截止日期时间于最长延到]{0,24}"
                           r"(?:(\d{4})\s*[-/年]\s*)?(\d{1,2})\s*[-/月]\s*(\d{1,2})(?!\d)",tail)
            if not found:continue
            year,month,day=found.groups()
            if not any((not year or d[:4]==year) and d[5:]==f"{int(month):02}-{int(day):02}" for d in groups[match[0]]):
                raise ValueError(match[0]+"的报名截止与本轮核验记录不符，请核对后再生成文件")


class Turn:
    def __init__(self, run):
        self.run=run
        self.message=None
        self.completed=False
        self.error=""

    def event(self,e):
        kind=e.get("type","")
        item=e.get("item") or {}
        typ=item.get("type")
        if kind=="turn.completed":
            self.completed=True
            return
        if kind=="turn.failed":
            self.error=str((e.get("error") or {}).get("message",""))
            return
        if kind=="item.completed" and typ=="agent_message":
            if self.message:
                with database(True) as db:
                    step(db,self.run,self.message["id"],"update",self.message["text"],"done")
            self.message=item
            return
        if kind=="turn.started":
            with database(True) as db:
                step(db,self.run,"turn","connection","已连接 Codex","done")
            return
        if kind not in ("item.started","item.updated","item.completed") or typ not in ("web_search","mcp_tool_call","plan_update","todo_list"):
            return
        with database(True) as db:
            if self.message:
                step(db,self.run,self.message["id"],"update",self.message["text"],"done")
                self.message=None
            finished=kind=="item.completed"
            if typ=="web_search":
                record_search(db,self.run,item,finished)
            elif typ=="mcp_tool_call":
                failed=item.get("status")=="failed" or item.get("error") or (item.get("result") or {}).get("isError")
                step(db,self.run,item["id"],"tool",TOOL_LABELS.get(item.get("tool"),"调用校园工具"),
                     "failed" if failed else "done" if finished else "active")
            else:
                entries=item.get("items") or item.get("plan") or []
                label="；".join(str(t.get("text") or t.get("step") or "") for t in entries if isinstance(t,dict))
                if label:step(db,self.run,item["id"],"plan",label,"done" if finished else "active")


def consume(process, run, prompt, timeout=600):
    """Drain stdout while the process is alive; the caller owns cancellation/cleanup."""
    stream=queue.Queue()
    def read_stdout():
        try:
            for line in process.stdout:
                stream.put(line)
        finally:
            stream.put(None)
    threading.Thread(target=read_stdout,daemon=True).start()
    process.stdin.write(prompt.encode("utf-8"))
    process.stdin.close()
    turn=Turn(run)
    deadline=time.monotonic()+timeout
    next_check=0
    while True:
        now=time.monotonic()
        if now>=deadline:raise TimeoutError()
        if now>=next_check:
            with database() as db:
                if db.execute("SELECT status FROM run WHERE id=?",(run,)).fetchone()[0]=="stopping":
                    raise InterruptedError()
            next_check=now+0.5
        try:line=stream.get(timeout=.5)
        except queue.Empty:continue
        if line is None:break
        try:e=json.loads(line)
        except (ValueError,UnicodeError):continue
        if isinstance(e,dict):turn.event(e)
    process.wait(timeout=max(.1,deadline-time.monotonic()))
    return turn
