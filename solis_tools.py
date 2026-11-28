"""Private stdio MCP tools, scoped by the runner to one task and browser."""

import csv
import hashlib
import io
import json
import re
import sys
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import PurePath
from typing import Literal
from urllib.parse import urlsplit

import requests
import competition_bridge
import contest_query
import os
from datetime import datetime, timezone
from bs4 import BeautifulSoup
from mcp.server.fastmcp import FastMCP

from solis_store import database, register_source
from solis_documents import make_office
from solis_runtime import offline_request, public_url

mcp = FastMCP("solis")
RUN = ""


def active(db):
    row = db.execute("SELECT * FROM run WHERE id=?", (RUN,)).fetchone()
    if not row or row["status"] != "running":
        raise ValueError("任务已结束")
    return row


def trace(db, label):
    db.execute("INSERT INTO event(run,label) VALUES(?,?)", (RUN, label))


@mcp.tool()
def read_context() -> dict:
    """Read the current student's supplied profile, memory, sample dashboards and recent conversation."""
    with database(True) as db:
        row = active(db)
        data = json.loads(row["input"])
        trace(db, "读取会话与空间上下文")
        references = db.execute("""SELECT id,name FROM panel_source
            WHERE owner=? AND chat=? AND kind='link' ORDER BY id DESC""",(row["owner"],row["chat"]))
        memories = []
        if data["context"].get("memoryEnabled") is True:
            memories = [r[0] for r in db.execute("SELECT text FROM student_memory WHERE owner=? ORDER BY id DESC LIMIT 40", (row["owner"],))]
        return {"context": data["context"], "saved_memories":memories, "attachment": (data.get("attachment") or {}).get("name"),
                "saved_references":[{"id":"link-"+str(r["id"]),"name":r["name"]} for r in references]}


@mcp.tool()
def remember_preference(text: str) -> dict:
    """Save one preference the student explicitly asked to remember across chats. Quote their exact words."""
    text = text.strip()
    with database(True) as db:
        row = active(db)
        data = json.loads(row["input"])
        prompt = data.get("prompt", "")
        if (data["context"].get("memoryEnabled") is not True or not 1 <= len(text) <= 240 or text not in prompt
                or not re.search(r"记住|请记下|帮我记下|remember", prompt, re.I)
                or re.search(r"不要记|别记|不用记|do not remember|don't remember", prompt, re.I)):
            raise ValueError("只能保存用户本轮明确要求记住的原话，且须已开启记忆")
        db.execute("INSERT OR IGNORE INTO student_memory(owner,text,run) VALUES(?,?,?)", (row["owner"],text,RUN))
        trace(db, "保存了用户指定的记忆")
    return {"saved":text}


def sources(db, row):
    rows = db.execute(
        "SELECT id,input FROM run WHERE owner=? AND chat=? ORDER BY rowid DESC LIMIT 30",
        (row["owner"], row["chat"]),
    )
    files = []
    for r in rows:
        a = json.loads(r["input"]).get("attachment")
        if a:
            files.append(("upload-"+r["id"], a["name"], a["text"]))
    rows = db.execute("""SELECT a.* FROM artifact a JOIN run r ON r.id=a.run
        WHERE r.owner=? AND r.chat=? ORDER BY a.id DESC LIMIT 50""", (row["owner"], row["chat"]))
    files.extend(("artifact-"+str(r["id"]), r["name"], r["content"]) for r in rows)
    links = db.execute("""SELECT id,name,locator,excerpt FROM panel_source
        WHERE owner=? AND chat=? AND kind='link' ORDER BY id DESC""", (row["owner"], row["chat"]))
    files.extend(("link-"+str(r["id"]), r["name"], r["locator"]+"\n"+r["excerpt"]) for r in links)
    project=json.loads(row["input"]).get("context",{}).get("projectId")
    if project:
        files.extend(("project-"+str(r["id"]),r["name"],r["content"]) for r in db.execute(
            "SELECT * FROM project_material WHERE owner=? AND project=? ORDER BY id DESC",(row["owner"],project)))
    return files


@mcp.tool()
def list_files() -> list[dict]:
    """List available uploads and produced files in this conversation, newest first within each category."""
    with database(True) as db:
        files = sources(db, active(db))
        trace(db, "列出本次会话的资料")
        return [{"id":i, "name":n, "characters":len(t)} for i,n,t in files]


@mcp.tool()
def search_competitions(query: str = "", scope: Literal["catalog","saved","planned"] = "catalog", limit: int = 8,
                        status: Literal["all","upcoming","open","closed","unknown"] = "all", group: str = "",
                        after: str = "", before: str = "", offset: int = 0) -> dict:
    """Search Fieldwork's monitored local competition catalog, bookmarks or participation plan.
    Search by a short name, category or event ID. Deadlines retain edition, group, source and verification time.
    Use YYYY-MM-DD after/before, group (e.g. 本科), status upcoming for a future deadline or open for a known opening.
    Inspect coverage and next_offset. Upcoming deadlines alone do not establish eligibility."""
    if not 1 <= limit <= 20 or len(query) > 160 or offset < 0:
        raise ValueError("每次可查 1 至 20 项，关键词最多 160 字")
    with database() as db:
        personal = json.loads(active(db)["input"]).get("competition")
    if scope != "catalog" and (not personal or personal.get("unavailable")):
        return {"events":[], "status":"竞野未连接" if personal else "请先在竞野登录，再重新提问"}
    data = competition_bridge.snapshot()
    ids = None if scope == "catalog" else set(personal[scope])
    matches,counts=contest_query.select(data["events"],data["today"],query,ids,status,group,after,before)
    events=matches[offset:offset+limit]
    with database(True) as db:
        run = active(db)
        for event in events:
            for kind,d in (event["deadlines"] or {}).items():
                if not d or not public_url(d.get("url")):
                    continue
                url = d["url"]
                content = "\n".join(str(v) for v in (d.get("edition"),d.get("scope"),d.get("label"),d.get("instant") or d.get("day"),
                    d.get("evidence"),("已核验 " if d.get("confirmed") else "待复核，上次记录 ")+(d.get("verified") or "")) if v)
                digest = hashlib.sha256((url+content).encode()).hexdigest()
                sid = register_source(db,run,"catalog",json.dumps([url,digest]),event["name"],content)
                db.execute("INSERT OR IGNORE INTO source_read(run,source) VALUES(?,?)",(RUN,sid))
                db.execute("INSERT OR REPLACE INTO deadline_fact VALUES(?,?,?,?,?)",(RUN,event["id"],kind,event["name"],json.dumps({**d,"sourceId":sid})))
                if d.get("confirmed"):
                    db.execute("INSERT OR REPLACE INTO web_result VALUES(?,?,?,?,?,0)",
                               (RUN,"catalog:"+digest,url,event["name"],content))
        trace(db,"读取竞野赛事目录 · "+str(len(events))+" 项")
    return {"events":events,"matched":len(matches),"coverage":counts,"catalog_total":len(data["events"]),
            "next_offset":offset+limit if offset+limit<len(matches) else None,"today":data["today"],"source":"竞野官网监控记录"}


@mcp.tool()
def search_social_events(query: str = "", platform: Literal["","wechat","douyin","x","organizer"] = "", category: str = "") -> dict:
    """Find recently detected student competition posts by category. Social posts are unverified leads.
    Include the original post link and distinguish qualification evidence from official deadlines."""
    import social_events
    result=social_events.listing(platform,category,query,20)
    with database(True) as db:
        run=active(db)
        for event in result["events"]:
            for post in event["sources"]:
                url=post["url"]
                sid=register_source(db,run,"social",url,event["name"],event["audience"])
                db.execute("INSERT OR IGNORE INTO source_read VALUES(?,?)",(RUN,sid))
                db.execute("INSERT OR REPLACE INTO web_result VALUES(?,?,?,?,?,0)",(RUN,"social:"+str(sid),url,event["name"],event["audience"]))
        trace(db,"查询社交平台赛事线索")
    return result


@mcp.tool()
def find_hackathons(keyword: str = "", limit: int = 3) -> dict:
    """Look up open Devpost hackathons and read their event pages. Use an empty keyword for a broad search.
    The event summary is public source material. Submission deadlines and eligibility must be quoted from it."""
    with database() as db:
        request_data = json.loads(active(db)["input"])
    if offline_request(request_data["prompt"]):
        raise ValueError("这次任务要求离线处理")
    if len(keyword) > 120 or not 1 <= limit <= 5:
        raise ValueError("关键词最多 120 字，每次查 1 至 5 项")
    params = {"status[]":"open", "per_page": min(limit * 2, 10), "search":keyword}
    hits = []
    try:
        listing = requests.get("https://devpost.com/api/hackathons", params=params, timeout=12)
        listing.raise_for_status()
        candidates = listing.json()["hackathons"]
    except (requests.RequestException, KeyError, ValueError) as exc:
        raise ValueError("赛事目录暂时无法读取") from exc
    for event in candidates:
        url = event.get("url", "")
        if (event.get("open_state") != "open" or event.get("invite_only")
                or not re.fullmatch(r"https://[a-z0-9-]+\.devpost\.com/?", url)):
            continue
        try:
            page = requests.get(url, timeout=8, allow_redirects=False)
            if page.status_code != 200:
                continue
            html = BeautifulSoup(page.content, "html.parser")
            detail = html.select_one("#challenge-information")
            if not detail:
                continue
            excerpt = " ".join(detail.stripped_strings)[:1400]
            title = str(event.get("title") or urlsplit(url).hostname)[:200]
            description = html.select_one("#challenge-description")
            hits.append({"title":title, "url":url, "event_page":excerpt,
                         "description":" ".join(description.stripped_strings)[:650] if description else ""})
        except requests.RequestException:
            continue
        if len(hits) == limit:
            break
    with database(True) as db:
        scope = active(db)
        for hit in hits:
            sid = register_source(db, scope, "web", hit["url"], hit["title"], hit["event_page"])
            db.execute("INSERT OR IGNORE INTO source_read(run,source) VALUES(?,?)", (RUN, sid))
            db.execute("INSERT OR REPLACE INTO web_result VALUES(?,?,?,?,?,1)",
                       (RUN, hit["url"], hit["url"], hit["title"], hit["event_page"]))
        trace(db, "核对 Devpost 活动页 · "+str(len(hits))+" 项")
    return {"events":hits,"coverage":"Devpost 公开赛事。未取得的报名资格和截止时间请标明待核实。"}


def source(db, file_id):
    run = active(db)
    for key,name,text in sources(db, run):
        if key == file_id:
            kind, locator = key.split("-", 1)
            if kind == "link":
                sid = int(locator)
            else:
                if kind == "artifact":
                    kind = "version"
                    locator = db.execute("SELECT MAX(id) FROM artifact_version WHERE artifact=?", (locator,)).fetchone()[0]
                sid = register_source(db, run, kind, locator, name, text if kind=="project" else "")
            db.execute("INSERT OR IGNORE INTO source_read(run,source) VALUES(?,?)", (RUN,sid))
            return name,text
    raise ValueError("文件不属于此会话或已超出最近资料范围")


@mcp.tool()
def read_file(file_id: str, offset: int = 0) -> dict:
    """Read up to 12000 characters from a listed file. Continue at next_offset when present."""
    with database(True) as db:
        name,text = source(db,file_id)
        start = max(0, offset)
        trace(db, "读取资料 · "+name)
        return {"name":name, "text":text[start:start+12000],
                "next_offset":start+12000 if len(text)>start+12000 else None}


@mcp.tool()
def summarize_csv(file_id: str, value_column: str, group_column: str = "") -> dict:
    """Calculate count, sum, minimum, maximum and mean of one numeric CSV column, optionally per group."""
    with database(True) as db, localcontext() as ctx:
        name,text = source(db,file_id)
        reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
        columns = reader.fieldnames or []
        if value_column not in columns or (group_column and group_column not in columns):
            raise ValueError("列名不匹配，可用列为 "+str(columns[:50]))
        groups,skipped = {},0
        for line in reader:
            try:
                v = Decimal((line[value_column] or "").strip())
                if not v.is_finite() or abs(v.adjusted())>100 or len(v.as_tuple().digits)>100:
                    raise InvalidOperation()
            except (InvalidOperation,ValueError):
                skipped += 1
                continue
            label = line[group_column] if group_column else "全部"
            groups.setdefault(label,[]).append(v)
            if len(groups)>250:
                raise ValueError("分组超过 250 个，请改用其他分组列")
        ctx.prec=220
        result = {k:{"count":len(v), "sum":str(sum(v)), "min":str(min(v)), "max":str(max(v)),
                     "mean":format(sum(v)/len(v),".12g")} for k,v in groups.items()}
        trace(db, "计算 CSV · "+name+" · "+value_column)
        return {"groups":result,"skipped_non_numeric":skipped}


@mcp.tool()
def write_artifact(filename: str, content: str) -> dict:
    """Save a downloadable file. Use Markdown content for .docx, CSV rows with a header for .xlsx.
    Plain .md, .txt, .csv, .json and .ics are also supported. The server creates real Office binaries."""
    filename=filename.strip()
    if not filename or len(filename)>110 or re.search(r'[<>:"/\\|?*\x00-\x1f]',filename):
        raise ValueError("请使用简短文件名，不能包含路径")
    ext=PurePath(filename).suffix.lower()
    if ext not in {".md",".txt",".csv",".json",".ics",".docx",".xlsx"} or not 0<len(content)<=220000:
        raise ValueError("文件类型或大小不支持")
    if ext==".json":
        json.loads(content)
    from solis_runtime import check_document_dates
    with database() as db:
        check_document_dates(db,RUN,content)
    body=make_office(filename,content)
    with database(True) as db:
        run = active(db)
        if db.execute("SELECT COUNT(*) FROM artifact WHERE run=? AND name<>?",(RUN,filename)).fetchone()[0]>=12:
            raise ValueError("每次任务最多生成 12 个文件")
        previous = db.execute("""SELECT v.id,v.artifact,v.content FROM artifact_version v
            JOIN artifact a ON a.id=v.artifact JOIN run r ON r.id=a.run
            WHERE r.owner=? AND r.chat=? AND a.name=? ORDER BY v.id DESC LIMIT 1""",
            (run["owner"],run["chat"],filename)).fetchone()
        file_id = db.execute("""INSERT INTO artifact(run,name,content,body) VALUES(?,?,?,?)
            ON CONFLICT(run,name) DO UPDATE SET content=excluded.content,body=excluded.body RETURNING id""",
            (RUN,filename,content,body)).fetchone()[0]
        if not previous or previous["artifact"] != file_id or previous["content"] != content:
            db.execute("INSERT INTO artifact_version(artifact,previous,content) VALUES(?,?,?)",
                       (file_id, previous["id"] if previous else None, content))
        trace(db,"生成文件 · "+filename)
        return {"saved":filename,"characters":len(content)}


@mcp.tool()
def list_tasks() -> list[dict]:
    """Read recent real tasks across the student's learning, competition and career spaces."""
    with database(True) as db:
        row=active(db)
        trace(db,"查看三个空间的真实待办")
        return [dict(r) for r in db.execute("""SELECT t.id,t.domain,t.title,t.done,t.project_key,t.event_id,t.due_at,t.remind_at FROM task t
            JOIN run r ON r.id=t.run WHERE r.owner=? ORDER BY t.id DESC LIMIT 80""",(row["owner"],))]


def timestamp(value):
    if not value: return ""
    stamp=datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("请提供含时区的 ISO 时间，例如 2026-12-01T09:00:00+08:00")
    return stamp.astimezone(timezone.utc).isoformat(timespec="seconds")


def project_key(run):
    context=json.loads(run["input"]).get("context",{})
    return context.get("projectId") or context.get("project") or ""


@mcp.tool()
def join_competition(event_id: str) -> dict:
    """Add a competition to the signed-in student's actual Fieldwork plan, on explicit request."""
    with database() as db:
        active(db)
    catalog=competition_bridge.snapshot()
    event=next((e for e in catalog["events"] if e["id"]==event_id),None)
    if not event: raise ValueError("请先查询竞野赛事 ID")
    competition_bridge.write_plan(os.getenv("SOLIS_FW_SESSION"),event_id)
    with database(True) as db:
        row=active(db)
        payload=json.loads(row["input"])
        personal=payload.setdefault("competition",{"planned":[],"saved":[]})
        if event_id not in personal["planned"]: personal["planned"].append(event_id)
        db.execute("UPDATE run SET input=? WHERE id=?",(json.dumps(payload,ensure_ascii=False),RUN))
        db.execute("INSERT OR IGNORE INTO joined_event VALUES(?,?,?)",(RUN,event_id,event["name"]))
        trace(db,"竞野已确认参赛计划 · "+event["name"])
    return {"planned":True,"event":event_id,"name":event["name"]}


@mcp.tool()
def add_tasks(domain: Literal["study","contest","career"], titles: list[str], event_id: str = "", due_at: str = "", remind_at: str = "") -> dict:
    """Add requested tasks to a real domain dashboard. Only use when the user asks to create or schedule tasks."""
    due_at=timestamp(due_at)
    remind_at=timestamp(remind_at)
    if remind_at and due_at and remind_at>due_at:
        raise ValueError("提醒时间应早于或等于截止时间")
    if remind_at and datetime.fromisoformat(remind_at)<=datetime.now(timezone.utc):
        raise ValueError("提醒时间已过")
    if event_id and domain!="contest":
        raise ValueError("赛事事项请选择竞赛空间")
    titles=list(dict.fromkeys(t.strip() for t in titles))
    if not 1<=len(titles)<=20 or any(not t or len(t)>180 for t in titles):
        raise ValueError("每次写入 1 至 20 条待办，每条至多 180 字")
    with database() as db:
        row=active(db)
        project=project_key(row)
    if event_id:
        if any(len(title)>80 for title in titles): raise ValueError("竞野日历事项标题最多 80 字")
        for title in titles:
            key=hashlib.sha256(json.dumps([row["owner"],project,event_id,title]).encode()).hexdigest()
            competition_bridge.write_plan(os.getenv("SOLIS_FW_SESSION"),event_id,due_at=due_at,title=title,
                                          allow_join=False,item_key=key)
    with database(True) as db:
        row=active(db)
        for title in titles:
            existing=db.execute("""SELECT t.id FROM task t JOIN run r ON r.id=t.run
                WHERE r.owner=? AND t.domain=? AND t.title=? AND t.project_key=? AND t.event_id=? AND t.done=0""",
                (row["owner"],domain,title,project,event_id)).fetchone()
            if not existing:
                existing=db.execute("INSERT INTO task(run,domain,title,project_key,event_id,due_at,remind_at) VALUES(?,?,?,?,?,?,?) ON CONFLICT(run,domain,project_key,event_id,title) DO UPDATE SET done=0,due_at=excluded.due_at,remind_at=excluded.remind_at,dismissed=0 RETURNING id",
                           (RUN,domain,title,project,event_id,due_at,remind_at)).fetchone()
            elif due_at or remind_at:
                db.execute("""UPDATE task SET due_at=coalesce(nullif(?,''),due_at),
                    dismissed=CASE WHEN ?<>'' AND ?<>remind_at THEN 0 ELSE dismissed END,
                    remind_at=coalesce(nullif(?,''),remind_at) WHERE id=?""",(due_at,remind_at,remind_at,remind_at,existing[0]))
            db.execute("INSERT OR IGNORE INTO task_receipt VALUES(?,?)",(RUN,existing[0]))
        trace(db,"写入空间待办 · "+{"study":"学习","contest":"竞赛","career":"就业"}[domain])
    return {"recorded":titles,"domain":domain,"event":event_id,"due_at":due_at,"remind_at":remind_at}


if __name__=="__main__":
    RUN=sys.argv[1]
    mcp.run(transport="stdio")
