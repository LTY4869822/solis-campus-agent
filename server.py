"""Fieldwork web service. Run python server.py to serve the five-page workspace."""

import base64
import hashlib
import json
import re
import secrets
import threading
import time
import uuid
import zipfile
from datetime import date, datetime
from io import BytesIO
from tempfile import SpooledTemporaryFile
from urllib.parse import urlsplit

from flask import Flask, abort, jsonify, request, send_file, send_from_directory
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

import agent_model
import artifact_review
import project_agent
import workspace_files
from event_dates import deadline_keys, deadline_view, scoped_dates
from monitor import CN, INTERVAL, EVENT_SCOPES, matches_official, notice_title
from monitor import run as monitor_loop
from storage import BY_ID, CATALOG, ROOT, connection, dump, now, setup

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 15 * 1024 * 1024
signal = threading.Condition()
waiting_clients = threading.BoundedSemaphore(24)


def notify_clients():
    with signal:
        signal.notify_all()


project_agent.notify = notify_clients
PUBLIC = {
    "index.html",
    "app.js",
    "live.js",
    "style.css",
    "workspace-pages.js",
    "workspace-pages.css",
    "live.css",
}


def uid():
    return uuid.uuid4().hex


def fail(message, code=400):
    abort(code, description=message)


def text(data, key, limit, optional=False):
    value = data.get(key, "")
    if (
        not isinstance(value, str)
        or len(value.strip()) > limit
        or (not optional and not value.strip())
    ):
        fail("请检查填写内容：" + key)
    return value.strip()


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def who(db):
    token = request.cookies.get("fw_session", "")
    if not token:
        return None
    return db.execute(
        "SELECT a.id,a.name FROM session s JOIN account a ON a.id=s.user WHERE s.token=? AND s.expires>?",
        (token_hash(token), int(time.time())),
    ).fetchone()


@app.errorhandler(HTTPException)
def error(exc):
    return jsonify(error=exc.description), exc.code


@app.before_request
def origin():
    if request.method == "POST":
        origin_url = request.headers.get("Origin")
        if origin_url and urlsplit(origin_url).netloc != request.host:
            fail("来源不匹配", 403)
        if not request.is_json:
            fail("需要 JSON 请求", 415)
        if not isinstance(request.get_json(), dict):
            fail("请求内容应为对象")


@app.after_request
def headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    if request.path.startswith("/api/") or request.path == "/":
        resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/")
def index():
    return send_from_directory(ROOT, "index.html")


@app.get("/<name>")
def resource(name):
    if name not in PUBLIC:
        abort(404)
    return send_from_directory(ROOT, name)


@app.get("/assets/<path:name>")
def asset(name):
    return send_from_directory(ROOT / "assets", name)


@app.post("/api/auth/<mode>")
def auth(mode):
    data = request.get_json()
    with connection(True) as db:
        if mode == "logout":
            db.execute(
                "DELETE FROM session WHERE token=?",
                (token_hash(request.cookies.get("fw_session", "")),),
            )
            resp = jsonify(ok=True)
            resp.delete_cookie("fw_session")
            return resp
        if mode not in ("register", "login"):
            abort(404)
        name = text(data, "name", 40)
        password = data.get("password", "")
        if not isinstance(password, str) or not 8 <= len(password) <= 128:
            fail("密码须为 8 至 128 个字符")
        row = db.execute("SELECT * FROM account WHERE name=?", (name,)).fetchone()
        if mode == "register":
            if row:
                fail("该用户名已被使用", 409)
            user = uid()
            db.execute(
                "INSERT INTO account VALUES(?,?,?)",
                (user, name, generate_password_hash(password)),
            )
        else:
            if not row or not check_password_hash(row["password"], password):
                fail("用户名或密码错误", 401)
            user = row["id"]
        token = secrets.token_urlsafe(32)
        db.execute("DELETE FROM session WHERE expires<?", (int(time.time()),))
        db.execute(
            "INSERT INTO session VALUES(?,?,?)",
            (token_hash(token), user, int(time.time()) + 2592000),
        )
    resp = jsonify(ok=True)
    resp.set_cookie(
        "fw_session",
        token,
        httponly=True,
        secure=request.is_secure,
        samesite="Lax",
        max_age=2592000,
    )
    return resp


def blank():
    return {
        "tasks": [{"text": "核对当届赛事要求", "done": False}],
        "files": [],
        "chats": [],
    }


def entry(db, user, e, create=False):
    row = db.execute(
        "SELECT * FROM entry WHERE user=? AND event=?", (user, e)
    ).fetchone()
    if row:
        return row
    if not create:
        fail("请先加入这场赛事", 404)
    private = uid()
    db.execute("INSERT INTO workspace VALUES(?,?,?)", (private, e, dump(blank())))
    db.execute(
        "INSERT INTO entry VALUES(?,?,?,?,?)",
        (user, e, private, None, dump({"awards": []})),
    )
    return entry(db, user, e)


def get_work(db, ref):
    return json.loads(
        db.execute("SELECT data FROM workspace WHERE id=?", (ref,)).fetchone()[0]
    )


def store_file(db, data, owner=None, room=None, proof=False):
    name = text(data, "name", 180)
    try:
        raw = base64.b64decode(data.get("base64", ""), validate=True)
    except (TypeError, ValueError):
        fail("无效的附件内容")
    if not 0 < len(raw) <= 10 * 1024 * 1024:
        fail("附件须为 10 MB 以内的非空文件")
    if proof and not (
        raw.startswith((b"%PDF-", b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff"))
        or raw[:4] == b"RIFF"
        and raw[8:12] == b"WEBP"
    ):
        fail("证明支持 PDF、PNG、JPEG 或 WebP")
    fid = uid()
    db.execute("INSERT INTO asset VALUES(?,?,?,?,?)", (fid, room, owner, name, raw))
    return {"id": fid, "name": name, "url": "/api/files/" + fid}


def accessible_file(fid):
    with connection() as db:
        u = who(db)
        if not u:
            fail("请登录", 401)
        item = db.execute(
            """SELECT * FROM asset WHERE id=? AND (owner=? OR workspace IN
                        (SELECT personal FROM entry WHERE user=? UNION SELECT team FROM entry WHERE user=?))""",
            (fid, u["id"], u["id"], u["id"]),
        ).fetchone()
        if not item:
            abort(404)
        return item


@app.get("/api/files/<fid>")
def download(fid):
    item = accessible_file(fid)
    return send_file(
        BytesIO(item["body"]),
        as_attachment=True,
        download_name=item["name"],
        mimetype="application/octet-stream",
    )


@app.get("/api/files/<fid>/view")
def file_preview(fid):
    return workspace_files.preview(accessible_file(fid))


@app.post("/api/files/<fid>/reveal")
def reveal_file(fid):
    item = accessible_file(fid)
    if not item["workspace"]:
        abort(404)
    if (
        request.remote_addr not in ("127.0.0.1", "::1")
        or urlsplit(request.host_url).hostname not in ("localhost", "127.0.0.1", "::1")
        or request.headers.get("Forwarded")
        or request.headers.get("X-Forwarded-For")
    ):
        fail("系统文件夹仅支持在运行竞野的本机打开，可在项目仓库中定位。", 403)
    try:
        path = workspace_files.reveal(item)
    except OSError:
        fail("当前系统无法打开文件管理器，可在仓库中定位或下载原件。", 503)
    return jsonify(path=path)


@app.get("/api/final/<event>")
def final_archive(event):
    if event not in BY_ID:
        abort(404)
    with connection() as db:
        user = who(db)
        if not user:
            abort(401)
        membership = entry(db, user["id"], event)
        room = membership["team"] or membership["personal"]
        selected = [f for f in get_work(db, room)["files"] if f.get("final")]
        if not selected:
            fail("请先为提交材料选定最终版", 404)
        package = SpooledTemporaryFile(max_size=8 * 1024 * 1024)
        with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_STORED) as archive:
            for index, item in enumerate(selected, 1):
                name = item["name"].replace(chr(92), "/").rsplit("/", 1)[-1]
                raw = db.execute(
                    "SELECT body FROM asset WHERE id=? AND workspace=?",
                    (item["id"], room),
                ).fetchone()
                if raw:
                    archive.writestr(
                        f"{index:02d}/{name}"
                        if name not in (".", "..", "")
                        else f"{index:02d}/file",
                        raw[0],
                    )
    package.seek(0)
    return send_file(
        package,
        mimetype="application/zip",
        as_attachment=True,
        download_name="竞野-项目最终版.zip",
    )


def list_public(db):
    teams = []
    for row in db.execute("""SELECT t.*, count(e.user) AS have FROM team t LEFT JOIN entry e ON e.team=t.id
                             GROUP BY t.id ORDER BY t.rowid DESC"""):
        teams.append(
            dict(
                json.loads(row["info"]),
                id=row["id"],
                event=row["event"],
                have=row["have"],
                max=row["capacity"],
                owner=row["owner"],
            )
        )
    seekers = [
        dict(
            json.loads(r["info"]),
            id=r["id"],
            event=r["event"],
            author=r["name"],
            owner=r["user"],
        )
        for r in db.execute(
            "SELECT s.*,a.name FROM seeker s JOIN account a ON a.id=s.user ORDER BY s.rowid DESC"
        )
    ]
    return teams, seekers


def current_state(db, u):
    teams, seekers = list_public(db)
    s = {
        "saved": [],
        "projects": {},
        "teams": teams,
        "seekers": seekers,
        "notes": [],
        "invites": [],
    }
    if not u:
        return s
    user = u["id"]
    s["invites"] = [
        dict(row)
        for row in db.execute(
            "SELECT i.team,i.recipient,t.event FROM invitation i JOIN team t ON t.id=i.team WHERE i.recipient=? OR t.owner=?",
            (user, user),
        )
    ]
    s["saved"] = [
        r[0] for r in db.execute("SELECT event FROM bookmark WHERE user=?", (user,))
    ]
    s["notes"] = [
        dict(json.loads(r["info"]), id=r["id"], event=r["event"])
        for r in db.execute("SELECT * FROM note WHERE user=?", (user,))
    ]
    for row in db.execute("SELECT * FROM entry WHERE user=?", (user,)):
        room = row["team"] or row["personal"]
        data = get_work(db, room)
        view = db.execute(
            "SELECT thread FROM agent_view WHERE room=? AND user=?", (room, user)
        ).fetchone()
        thread = view[0] if view else 0
        data["agentThread"] = thread
        data["inputFiles"] = artifact_review.thread_inputs(db, room, thread)
        data["agentThreads"] = [
            dict(t)
            for t in db.execute(
                "SELECT id,title,created FROM agent_thread WHERE room=? ORDER BY id DESC",
                (room,),
            )
        ]
        data["agentThreads"].append({"id": 0, "title": "项目初始对话", "created": ""})
        data["agentRuns"] = project_agent.history(db, room, limit=12, thread=thread)
        s["projects"][row["event"]] = dict(
            data,
            **json.loads(row["info"]),
            event=row["event"],
            team=row["team"],
            room=row["team"] or row["personal"],
        )
    return s


def catalog(db):
    deadlines = {
        (r["event"], r["kind"]): r for r in db.execute("SELECT * FROM event_deadline")
    }
    monitors = {r["url"]: r for r in db.execute("SELECT * FROM monitor")}
    subscriptions = {
        r["event"]: dict(r) for r in db.execute("SELECT * FROM coverage_feed")
    }
    directories = {
        r["event"]: dict(r) for r in db.execute("SELECT * FROM directory_check")
    }
    styles = {
        "学科竞赛": ("model", "STUDY\nFIELD."),
        "企业挑战": ("build", "BUILD\nSPRINT."),
        "创意设计": ("design", "DESIGN\nFIELD."),
        "黑客松": ("circuit", "HACK\nFIELD."),
    }
    items = []
    for e in CATALOG:
        m = monitors.get(e["url"])
        dates = json.loads(m["dates"] or "{}") if m else {}
        dates = scoped_dates(dates, e)
        art, en = styles[e["category"]]
        health = m["health"] if m else "待检查" if e["url"] else "待补充官网"
        if m and health == "已同步" and e["id"] in EVENT_SCOPES and not dates:
            items_for_source = (
                json.loads(m["snapshot"] or "{}").get("entries", {}).values()
            )
            if not any(
                matches_official(e["id"], item["title"]) for item in items_for_source
            ):
                health = "仅页面变更"
        items.append(
            dict(
                id=e["id"],
                name=e["name"],
                alias=e.get("display", ""),
                type=e["type"],
                directoryNo=e.get("directoryNo"),
                cat=e["category"],
                url=e["url"],
                art=art,
                en=en,
                mode="见当届章程",
                size="以官网为准",
                open=dates.get("open", ""),
                end=dates.get("end", ""),
                delivery=dates.get("delivery", ""),
                evidence=dates.get("evidence", ""),
                evidenceUrl=dates.get("url", e["url"]),
                home=e.get("home", e["url"]),
                endTime=dates.get("endTime", ""),
                startTime=dates.get("startTime", ""),
                health=health,
                subscription=subscriptions.get(e["id"]),
                directory=directories.get(e["id"]),
                stages=dates.get("stages", []),
                knownOnly=bool(
                    m and json.loads(m["snapshot"] or "{}").get("knownOnly")
                ),
                registrationState=dates.get("registrationState", ""),
                dateScope=dates.get("scope") or e["name"],
                deadlines={
                    kind: deadline_view(
                        e, dates, kind, m, deadlines.get((e["id"], kind))
                    )
                    for kind in deadline_keys(e)
                },
                checked=m["checked"] if m else "",
                success=m["success"] if m else "",
            )
        )
    priority = [
        "ugnas",
        "blue-tech",
        "blue-ip",
        "blue-design",
        "c25",
        "c05",
        "c10",
        "c23",
    ]
    return sorted(
        items,
        key=lambda e: priority.index(e["id"]) if e["id"] in priority else len(priority),
    )


NEWS_ORDER = """baseline ASC, CASE WHEN baseline=0 THEN found
               WHEN published<=date('now','+8 hours') THEN published ELSE '' END DESC, id DESC"""


def read_news(db, urls, limit, event=None):
    placeholders = ",".join("?" for _ in urls)
    query = f"SELECT id,source,url,title,kind,found,published,baseline FROM news WHERE source IN ({placeholders}) ORDER BY {NEWS_ORDER} LIMIT ?"
    items = []
    seen = set()
    for row in db.execute(query, (*urls, limit * 4)):
        item = dict(row)
        ids = (
            (event,)
            if event
            else [e["id"] for e in CATALOG if e["url"] == item["source"]]
        )
        if ids and not any(matches_official(eid, item["title"]) for eid in ids):
            continue
        item["title"] = notice_title(item["title"])
        key = (item["source"], item["url"], item["title"])
        if key in seen:
            continue
        seen.add(key)
        items.append(item)
        if len(items) == limit:
            break
    return items


@app.get("/api/state")
def state():
    with connection() as db:
        user = who(db)
        urls = tuple({item["url"] for item in CATALOG if item["url"]})
        news = read_news(db, urls, 80)
        return jsonify(
            user=dict(user) if user else None,
            state=current_state(db, user),
            events=catalog(db),
            news=news,
            revision=db.execute("SELECT n FROM revision").fetchone()[0],
            today=datetime.now(CN).date().isoformat(),
            interval=INTERVAL,
            agentEngine=agent_model.label(),
        )


@app.get("/api/solis/competition")
def solis_competition():
    from competition_bridge import project_catalog
    with connection() as db:
        user = who(db)
        saved, planned = [], []
        if user:
            saved = [r[0] for r in db.execute("SELECT event FROM bookmark WHERE user=?", (user["id"],))]
            planned = [r[0] for r in db.execute("SELECT event FROM entry WHERE user=?", (user["id"],))]
        events = [] if request.args.get("account") == "1" else catalog(db)
        return jsonify(project_catalog(events,user["name"] if user else None,saved,planned,
                                       datetime.now(CN).date().isoformat()))


@app.get("/api/news/<event>")
def event_news(event):
    if event not in BY_ID:
        abort(404)
    with connection() as db:
        record = BY_ID[event]
        official = read_news(db, (record["url"],), 40, event)
        return jsonify(
            official + public_stories(db, event) + directory_items(db, event)
        )


def directory_items(db, event=None):
    where = "WHERE event=?" if event else ""
    rows = db.execute(
        f"SELECT * FROM directory_listing {where} ORDER BY changed DESC,ends DESC LIMIT 60",
        (event,) if event else (),
    )
    return [
        dict(r, channel="平台收录", kind="赛事", publisher="赛氪", published="")
        for r in rows
    ]


def public_stories(db, event=None):
    where = "WHERE event=?" if event else ""
    rows = db.execute(
        f"SELECT event,url,title,publisher,published,found FROM coverage_story {where} ORDER BY published DESC,found DESC LIMIT 60",
        (event,) if event else (),
    )
    return [dict(r, channel="公开资讯", kind="资讯") for r in rows]


@app.get("/api/public-news")
def recent_public_stories():
    with connection() as db:
        return jsonify(public_stories(db) + directory_items(db))


@app.get("/api/wait")
def wait():
    rev = request.args.get("revision", type=int, default=-1)
    if not waiting_clients.acquire(blocking=False):
        with connection() as db:
            current = db.execute("SELECT n FROM revision").fetchone()[0]
        return jsonify(revision=current, retryAfter=2500)
    try:
        stop = time.monotonic() + 18
        while True:
            with connection() as db:
                current = db.execute("SELECT n FROM revision").fetchone()[0]
            if current != rev or time.monotonic() >= stop:
                return jsonify(revision=current)
            with signal:
                signal.wait(1.5)
    finally:
        waiting_clients.release()


@app.get("/api/draft/<event>")
def draft(event):
    with connection() as db:
        u = who(db)
        if not u:
            abort(401)
        return jsonify(get_work(db, entry(db, u["id"], event)["personal"]))


def agent_room(db, event, expected):
    user = who(db)
    if not user:
        abort(401)
    if event not in BY_ID:
        abort(404)
    membership = entry(db, user["id"], event)
    room = membership["team"] or membership["personal"]
    if expected != room:
        fail("项目空间已变化，请刷新后重试", 409)
    return user, room


@app.get("/api/projects/<event>/changes/<fid>")
def artifact_change(event, fid):
    with connection() as db:
        _, room = agent_room(db, event, request.args.get("room"))
        return jsonify(
            artifact_review.version_review(db, room, get_work(db, room)["files"], fid)
        )


@app.route("/api/agent/<event>", methods=["GET", "POST"])
def agent_endpoint(event):
    if request.method == "GET":
        with connection() as db:
            _, room = agent_room(db, event, request.args.get("room"))
            return jsonify(
                project_agent.history(
                    db,
                    room,
                    request.args.get("before", type=int),
                    20,
                    project_agent.checked_thread(
                        db,
                        room,
                        request.args.get("thread", type=int)
                        if "thread" in request.args
                        else 0,
                    ),
                )
            )
    data = request.get_json()
    with connection(True) as db:
        user, room = agent_room(db, event, data.get("room"))
        rid, created = project_agent.create(db, room, user["id"], data)
    if created:
        project_agent.pool.submit(project_agent.execute, rid)
    notify_clients()
    return jsonify(id=rid), 202


@app.post("/api/agent/<event>/threads")
def agent_threads(event):
    data = request.get_json()
    with connection(True) as db:
        user, room = agent_room(db, event, data.get("room"))
        if data.get("action") == "new":
            token = text(data, "token", 100, True)
            key = user["id"] + "/" + token if token else None
            existing = db.execute(
                "SELECT id FROM agent_thread WHERE room=? AND request_key=?",
                (room, key),
            ).fetchone()
            thread = (
                existing[0]
                if existing
                else db.execute(
                    "INSERT INTO agent_thread(room,title,created,request_key) VALUES(?,?,?,?)",
                    (room, text(data, "title", 60, True), now(), key),
                ).lastrowid
            )
        elif data.get("action") == "select":
            thread = project_agent.checked_thread(db, room, data.get("thread"))
        else:
            fail("未知对话操作")
        db.execute(
            "INSERT INTO agent_view(user,room,thread) VALUES(?,?,?) ON CONFLICT(user,room) DO UPDATE SET thread=excluded.thread",
            (user["id"], room, thread),
        )
        project_agent.bump(db)
    notify_clients()
    return jsonify(id=thread)


@app.post("/api/agent/<event>/<int:rid>")
def agent_decision(event, rid):
    data = request.get_json()
    with connection(True) as db:
        user, room = agent_room(db, event, data.get("room"))
        if data.get("action") == "archive":
            run = db.execute(
                "SELECT * FROM agent_run WHERE id=? AND room=?", (rid, room)
            ).fetchone()
            if not run:
                abort(404)
            if run["status"] not in ("ready", "applied", "dismissed"):
                fail("请等待 Agent 完成答复", 409)
            if not db.execute(
                "SELECT 1 FROM agent_artifact WHERE run=?", (rid,)
            ).fetchone():
                work = get_work(db, room)
                title = {
                    "summary": "项目进度简报",
                    "delivery": "项目交付检查",
                    "ask": "项目协作备忘",
                }[run["intent"]]
                name = title + ".md"
                note = (
                    "# "
                    + title
                    + "\n\n"
                    + run["prompt"]
                    + "\n\n"
                    + run["result"]
                    + "\n"
                )
                attachment = store_file(
                    db,
                    {"name": name, "base64": base64.b64encode(note.encode()).decode()},
                    room=room,
                )
                attachment.update(
                    origin="agent",
                    author=user["name"],
                    at=now(),
                    version=1 + sum(f["name"] == name for f in work["files"]),
                )
                work["files"].append(attachment)
                db.execute("UPDATE workspace SET data=? WHERE id=?", (dump(work), room))
                db.execute(
                    "INSERT INTO agent_artifact VALUES(?,?)", (rid, attachment["id"])
                )
                project_agent.bump(db)
        else:
            project_agent.decide(db, room, rid, data.get("action"), user["name"])
    notify_clients()
    return jsonify(ok=True)


@app.post("/api/command")
def command():
    data = request.get_json()
    with connection(True) as db:
        account = who(db)
        if not account:
            fail("请先登录工作区", 401)
        user = account["id"]
        op = data.get("op")
        e = data.get("event")
        if not isinstance(e, str) or e not in BY_ID:
            fail("赛事不存在")
        if op == "bookmark":
            if data.get("value"):
                db.execute("INSERT OR IGNORE INTO bookmark VALUES(?,?)", (user, e))
            else:
                db.execute("DELETE FROM bookmark WHERE user=? AND event=?", (user, e))
        elif op == "participate":
            entry(db, user, e, True)
        elif op in ("create-team", "join"):
            en = entry(db, user, e, True)
            if en["team"]:
                fail("你已加入本场赛事的队伍", 409)
            if op == "create-team":
                cap = data.get("max")
                if not isinstance(cap, int) or not 2 <= cap <= 20:
                    fail("队伍人数应为 2–20 人")
                info = {
                    k: text(data, k, 160 if k == "note" else 60)
                    for k in ("title", "role", "when", "note")
                }
                team = uid()
                db.execute(
                    "INSERT INTO workspace VALUES(?,?,?)", (team, e, dump(blank()))
                )
                db.execute(
                    "INSERT INTO team VALUES(?,?,?,?,?)",
                    (team, e, user, dump(info), cap),
                )
            else:
                team = data.get("team")
                t = db.execute(
                    "SELECT * FROM team WHERE id=? AND event=?", (team, e)
                ).fetchone()
                if not t:
                    abort(404)
                if (
                    db.execute(
                        "SELECT count(*) FROM entry WHERE team=?", (team,)
                    ).fetchone()[0]
                    >= t["capacity"]
                ):
                    fail("队伍已满", 409)
            db.execute(
                "UPDATE entry SET team=? WHERE user=? AND event=?", (team, user, e)
            )
            db.execute(
                "DELETE FROM invitation WHERE recipient=? AND team IN (SELECT id FROM team WHERE event=?)",
                (user, e),
            )
            db.execute("DELETE FROM seeker WHERE user=? AND event=?", (user, e))
        elif op == "invite":
            target = db.execute(
                "SELECT user FROM seeker WHERE id=? AND event=?", (data.get("seek"), e)
            ).fetchone()
            team = db.execute(
                "SELECT * FROM team WHERE owner=? AND event=?", (user, e)
            ).fetchone()
            if not target or not team:
                fail("需要同场赛事的找队需求和你创建的队伍", 404)
            if target[0] == user:
                fail("请选择其他同学")
            if (
                db.execute(
                    "SELECT count(*) FROM entry WHERE team=?", (team["id"],)
                ).fetchone()[0]
                >= team["capacity"]
            ):
                fail("队伍已满", 409)
            if db.execute(
                "SELECT 1 FROM entry WHERE user=? AND event=? AND team IS NOT NULL",
                (target[0], e),
            ).fetchone():
                fail("对方已经组队", 409)
            db.execute(
                "INSERT OR IGNORE INTO invitation VALUES(?,?)", (team["id"], target[0])
            )
        elif op == "decline":
            db.execute(
                "DELETE FROM invitation WHERE team=? AND recipient=?",
                (data.get("team"), user),
            )
        elif op == "seek":
            if db.execute(
                "SELECT 1 FROM entry WHERE user=? AND event=? AND team IS NOT NULL",
                (user, e),
            ).fetchone():
                fail("你已加入本场赛事的队伍", 409)
            db.execute(
                "INSERT INTO seeker VALUES(?,?,?,?)",
                (
                    uid(),
                    user,
                    e,
                    dump(
                        {
                            "role": text(data, "role", 60),
                            "note": text(data, "note", 180),
                        }
                    ),
                ),
            )
        elif op == "remove-seek":
            db.execute(
                "DELETE FROM seeker WHERE user=? AND id=?", (user, data.get("id"))
            )
        elif op == "plan":
            entry(db, user, e)
            try:
                date.fromisoformat(data["date"])
                datetime.strptime(data["time"], "%H:%M")
            except (KeyError, ValueError, TypeError):
                fail("请选择有效的日期和时间")
            key=data.get("solisKey","")
            if key and (not isinstance(key,str) or not re.fullmatch(r"[0-9a-f]{64}",key)):
                fail("日历事项编号无效")
            note_id=("solis-"+str(user)+"-"+key) if key else uid()
            db.execute(
                "INSERT INTO note VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET info=excluded.info WHERE note.user=excluded.user AND note.event=excluded.event",
                (
                    note_id,
                    user,
                    e,
                    dump(
                        {
                            "date": data["date"],
                            "time": data["time"],
                            "label": text(data, "label", 80),
                        }
                    ),
                ),
            )
        elif op == "remove-plan":
            db.execute("DELETE FROM note WHERE user=? AND id=?", (user, data.get("id")))
        elif op in ("work", "award"):
            en = entry(db, user, e)
            info = json.loads(en["info"])
            if op == "work":
                info.update(
                    workTitle=text(data, "title", 60),
                    contribution=text(data, "contribution", 300, True),
                )
            else:
                info["awards"].append(
                    {
                        "title": text(data, "title", 80),
                        "file": store_file(db, data, owner=user, proof=True),
                    }
                )
            db.execute(
                "UPDATE entry SET info=? WHERE user=? AND event=?",
                (dump(info), user, e),
            )
        elif op in (
            "task",
            "stage",
            "chat",
            "file",
            "final",
            "pin-file",
            "share-file",
            "source",
        ):
            en = entry(db, user, e)
            room = en["team"] or en["personal"]
            if data.get("room") != room:
                fail("项目成员关系已更新，请刷新后重试", 409)
            work = get_work(db, room)
            if not en["team"] and (
                op in ("chat", "share-file") or op == "file" and data.get("chat")
            ):
                fail("加入队伍后即可使用队聊", 409)
            if op == "source":
                url = artifact_review.source_url(text(data, "url", 2000))
                title = text(data, "title", 120, True) or urlsplit(url).hostname
                note = text(data, "note", 400, True)
                sources = work.setdefault("sources", [])
                if not any(s["url"] == url for s in sources):
                    sources.append(
                        dict(
                            url=url,
                            title=title,
                            note=note,
                            author=account["name"],
                            at=now(),
                        )
                    )
            elif op == "task":
                work["tasks"].append({"text": text(data, "text", 100), "done": False})
            elif op == "chat":
                work["chats"].append(
                    {
                        "author": account["name"],
                        "text": text(data, "text", 2000),
                        "at": now(),
                    }
                )
            elif op == "file":
                f = store_file(db, data, room=room)
                f.update(
                    origin="chat" if data.get("chat") else "upload",
                    artifact=not bool(data.get("chat")),
                    version=1 + sum(x["name"] == f["name"] for x in work["files"]),
                    author=account["name"],
                    at=now(),
                )
                work["files"].append(f)
                if data.get("chat"):
                    work["chats"].append(
                        {
                            "author": account["name"],
                            "file": len(work["files"]) - 1,
                            "at": now(),
                        }
                    )
            elif op in ("pin-file", "share-file"):
                idx = next(
                    (
                        i
                        for i, f in enumerate(work["files"])
                        if f["id"] == data.get("id")
                    ),
                    None,
                )
                if idx is None:
                    fail("本项目中找不到该文件", 404)
                if op == "pin-file":
                    work["files"][idx]["artifact"] = True
                else:
                    work["chats"].append(
                        {"author": account["name"], "file": idx, "at": now()}
                    )
            elif op == "final":
                target = next(
                    (f for f in work["files"] if f["id"] == data.get("id")), None
                )
                if not target:
                    abort(404)
                for f in work["files"]:
                    if f["name"] == target["name"]:
                        f["final"] = f["id"] == target["id"]
            else:
                idx = data.get("index")
                stage = data.get("stage")
                if (
                    not isinstance(idx, int)
                    or not 0 <= idx < len(work["tasks"])
                    or stage not in ("todo", "active", "done")
                ):
                    fail("无效任务")
                work["tasks"][idx].update(done=stage == "done", stage=stage)
            db.execute("UPDATE workspace SET data=? WHERE id=?", (dump(work), room))
        else:
            fail("未知操作")
        db.execute("UPDATE revision SET n=n+1")
    with signal:
        signal.notify_all()
    return jsonify(ok=True, file=f["id"]) if op == "file" else jsonify(ok=True)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--no-monitor", action="store_true")
    args = parser.parse_args()
    setup()
    project_agent.recover()
    if not args.no_monitor:
        threading.Thread(
            target=monitor_loop, name="official-monitor", daemon=True
        ).start()
    from waitress import serve

    print(f"竞野 FIELDWORK  http://{args.host}:{args.port}/", flush=True)
    serve(
        app,
        host=args.host,
        port=args.port,
        threads=32,
        max_request_body_size=app.config["MAX_CONTENT_LENGTH"],
    )
