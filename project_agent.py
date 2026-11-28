"""Persistent, room-scoped agent runs and proposal application."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

from werkzeug.exceptions import BadRequest, Conflict, NotFound

import agent_model
import delivery_review
from event_dates import scoped_dates, source_fresh
from workspace_files import office_text, text_body
from storage import BY_ID, connection, dump, now

pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="project-agent")
INTENTS = {"ask", "summary", "delivery"}
TEXT_TYPES = {".txt", ".md", ".csv", ".json", ".py", ".js", ".yaml", ".yml"}
READABLE = TEXT_TYPES | {".pdf", ".docx"}
notify = lambda: None


def bump(db):
    db.execute("UPDATE revision SET n=n+1")


def checked_thread(db, room, thread):
    if type(thread) is not int or thread < 0 or thread >= 2**63:
        raise BadRequest("对话编号无效")
    if (
        thread
        and not db.execute(
            "SELECT 1 FROM agent_thread WHERE id=? AND room=?", (thread, room)
        ).fetchone()
    ):
        raise NotFound("此项目中找不到这段对话")
    return thread


def history(db, room, before=None, limit=8, thread=0):
    cursor = min(max(before, 0), 2**63 - 1) if before is not None else 2**63 - 1
    rows = db.execute(
        """SELECT r.id,r.prompt,r.status,r.created,r.result,r.tasks,r.trace,r.engine,r.decision,a.name AS author,f.file AS artifact
                    FROM agent_run r JOIN account a ON a.id=r.author LEFT JOIN agent_artifact f ON f.run=r.id WHERE r.room=? AND r.thread=? AND r.id<?
                    ORDER BY r.id DESC LIMIT ?""",
        (room, thread, cursor, limit),
    )
    return [
        dict(dict(r), tasks=json.loads(r["tasks"]), trace=json.loads(r["trace"]))
        for r in rows
    ]


def create(db, room, user, data):
    prompt = data.get("prompt")
    intent = data.get("intent", "ask")
    thread = checked_thread(db, room, data.get("thread", 0))
    token = data.get("token")
    if (
        not isinstance(prompt, str)
        or not 1 <= len(prompt.strip()) <= 1200
        or not isinstance(intent, str)
        or intent not in INTENTS
    ):
        raise BadRequest("请填写 1 至 1200 字的项目问题。")
    if not isinstance(token, str) or not 12 <= len(token) <= 100:
        raise BadRequest("无效的请求编号。")
    existing = db.execute(
        "SELECT id,thread FROM agent_run WHERE room=? AND author=? AND token=?",
        (room, user, token),
    ).fetchone()
    if existing:
        if existing["thread"] != thread:
            raise Conflict("请求编号已用于另一段对话")
        return existing[0], False
    if db.execute(
        "SELECT 1 FROM agent_run WHERE room=? AND thread=? AND status IN ('queued','running')",
        (room, thread),
    ).fetchone():
        raise Conflict("这段对话已有运行中的请求。")
    if (
        db.execute(
            "SELECT count(*) FROM agent_run WHERE status IN ('queued','running')"
        ).fetchone()[0]
        >= 32
    ):
        raise Conflict("运行队列已满，请稍后再试。")
    fid = data.get("file") or None
    if fid:
        if not isinstance(fid, str):
            raise BadRequest("资料无效。")
        f = db.execute(
            "SELECT name FROM asset WHERE id=? AND workspace=?", (fid, room)
        ).fetchone()
        if not f:
            raise NotFound("此项目中找不到所选资料。")
    if intent == "ask" and delivery_review.requests_check(prompt):
        intent = "delivery"
    engine = agent_model.label() if intent == "ask" else "本地项目工具"
    rid = db.execute(
        """INSERT INTO agent_run(room,author,token,prompt,intent,file,status,created,engine,thread)
                      VALUES(?,?,?,?,?,?,'queued',?,?,?)""",
        (room, user, token, prompt.strip(), intent, fid, now(), engine, thread),
    ).lastrowid
    if thread:
        db.execute(
            "UPDATE agent_thread SET title=? WHERE id=? AND room=? AND title=''",
            (prompt.strip()[:36], thread, room),
        )
    bump(db)
    return rid, True


def record(rid, tool, detail, *, source_file=None, mode="read"):
    with connection(True) as db:
        row = db.execute(
            "SELECT trace FROM agent_run WHERE id=? AND status='running'", (rid,)
        ).fetchone()
        if not row:
            return False
        step = {"tool": tool, "detail": detail, "at": now()}
        if source_file:
            step.update(file=source_file, mode=mode)
        trace = json.loads(row[0]) + [step]
        db.execute("UPDATE agent_run SET trace=? WHERE id=?", (dump(trace), rid))
        if source_file:
            db.execute(
                "INSERT OR IGNORE INTO agent_input_file(run,file,mode) VALUES(?,?,?)",
                (rid, source_file, mode),
            )
        bump(db)
    notify()
    return True


def selected_text(db, room, fid, version=1, *, delivery=False):
    f = db.execute(
        "SELECT name,body FROM asset WHERE workspace=? AND id=?", (room, fid)
    ).fetchone()
    if not f:
        raise ValueError("所选资料已不可用。")
    ext = Path(f["name"]).suffix.lower()
    cap = 48000 if delivery else 1800
    limited = False
    if ext == ".pdf":
        from pypdf import PdfReader

        try:
            pages = PdfReader(BytesIO(f["body"])).pages
            page_limit = 24 if delivery else 3
            limited = len(pages) > page_limit
            text = "\n".join(p.extract_text() or "" for p in pages[:page_limit])
        except Exception as exc:
            raise ValueError("PDF 无法提取文字，请选择文本版文件。") from exc
    elif ext == ".docx":
        try:
            text = office_text(ext, f["body"])
        except Exception as exc:
            raise ValueError("Word 正文无法读取，请提供文本版章程。") from exc
    else:
        source = f["body"]
        text = text_body(source[: cap * 4])
        limited = len(source) > cap * 4
    if not text.strip():
        raise ValueError("文件中没有可读取的文字。")
    return {
        "文件名": f["name"],
        "摘录": text[:cap],
        "版本": version,
        "id": fid,
        "限长": limited or len(text) > cap,
    }


def snapshot(db, room):
    row = db.execute("SELECT event,data FROM workspace WHERE id=?", (room,)).fetchone()
    event = BY_ID[row["event"]]
    work = json.loads(row["data"])
    tasks = work["tasks"]
    files = work["files"]
    monitor = db.execute(
        "SELECT dates,health,success FROM monitor WHERE url=?", (event["url"],)
    ).fetchone()
    dates = json.loads(monitor["dates"] or "{}") if monitor else {}
    dates = scoped_dates(dates, event)

    def official_day(key):
        day = dates.get(key)
        if key == "end" and dates.get("groups"):
            day = "，".join(
                f"{label} {dates['groups'][group]['end']}"
                for group, label in event.get("registrationGroups", {}).items()
                if group in dates["groups"]
            )
        elif key == "end" and day and dates.get("endTime"):
            day += " " + dates["endTime"][11:16] + "（北京时间）"
        if not day:
            return "待核实"
        return (
            day
            if source_fresh(monitor["health"], monitor["success"])
            else f"{day}（上次官方日期，待复核）"
        )

    ctx = {
        "赛事": event["name"],
        "官网": event.get("home", event["url"]),
        "方向": event["type"],
        "报名截止": official_day("end"),
        "日期适用范围": dates.get("scope", event["name"]),
        "作品提交": official_day("delivery"),
        "官网读取情况": monitor["health"] if monitor else "待检查",
        "任务总数": len(tasks),
        "已完成": sum(bool(t.get("done")) for t in tasks),
        "进行中": sum(t.get("stage") == "active" and not t.get("done") for t in tasks),
        "任务": [
            {
                "任务": t["text"],
                "状态": "已完成"
                if t.get("done")
                else "进行中"
                if t.get("stage") == "active"
                else "待开始",
            }
            for t in tasks[-18:]
        ],
        "文件版本数": len(files),
        "最终版数量": sum(bool(f.get("final")) for f in files),
        "最近文件": [f["name"] + " v" + str(f["version"]) for f in files[-8:]],
        "最近队伍发言": [
            {"成员": m["author"], "发言": m["text"][:220]}
            for m in work.get("chats", [])[-4:]
            if m.get("text")
        ],
    }
    if work.get("sources"):
        ctx["成员提供的来源（链接与备注，未抓取网页正文）"] = [
            {"标题": s["title"], "网址": s["url"][:300], "备注": s["note"][:240]}
            for s in work["sources"][-5:]
        ]
    return ctx


def report(intent, ctx):
    todo = [t["任务"] for t in ctx["任务"] if t["状态"] != "已完成"]
    if intent == "summary":
        lines = [
            f"「{ctx['赛事']}」目前已完成 {ctx['已完成']}/{ctx['任务总数']} 项任务，进行中 {ctx['进行中']} 项。",
            "接下来关注：" + "、".join(todo[:3])
            if todo
            else (
                "当前没有未完成任务。"
                if ctx["已完成"] == ctx["任务总数"]
                else f"还有 {ctx['任务总数'] - ctx['已完成']} 项未完成，可在任务看板中查看。"
            ),
            f"仓库共有 {ctx['文件版本数']} 个文件版本，已选定 {ctx['最终版数量']} 份最终版。",
        ]
        if ctx["最近队伍发言"]:
            m = ctx["最近队伍发言"][-1]
            lines.append("最近的队伍讨论：" + m["成员"] + "提到「" + m["发言"] + "」。")
        return "\n\n".join(lines), []
    suggestions = []
    if ctx["作品提交"] == "待核实":
        suggestions.append("核对当届作品提交截止时间与提交入口")
    if not ctx["文件版本数"]:
        suggestions.append("上传参赛作品初稿并整理提交材料")
    elif not ctx["最终版数量"]:
        suggestions.append("复核项目仓库文件并选定提交用最终版")
    lines = [
        f"作品提交日期：{ctx['作品提交']}。报名截止：{ctx['报名截止']}。",
        f"项目仓库已保存 {ctx['文件版本数']} 个版本，已标记 {ctx['最终版数量']} 份最终版。",
    ]
    if ctx["最近文件"]:
        lines.append("最近文件：" + "、".join(ctx["最近文件"][-3:]) + "。")
    lines.append("请结合当届章程检查材料格式、签字和提交入口。")
    existing = {t["任务"] for t in ctx["任务"]}
    return "\n\n".join(lines), [s for s in suggestions if s not in existing]


def execute(rid):
    try:
        with connection(True) as db:
            changed = db.execute(
                "UPDATE agent_run SET status='running' WHERE id=? AND status='queued'",
                (rid,),
            ).rowcount
            if not changed:
                return
            row = db.execute("SELECT * FROM agent_run WHERE id=?", (rid,)).fetchone()
            bump(db)
        notify()
        room = row["room"]
        with connection() as db:
            ctx = snapshot(db, room)
            materials = json.loads(
                db.execute("SELECT data FROM workspace WHERE id=?", (room,)).fetchone()[
                    0
                ]
            )["files"]
            by_id = {f["id"]: f for f in materials}
            files = [
                f
                for f in reversed(materials)
                if Path(f["name"]).suffix.lower() in READABLE
            ][:8]
            ctx["可读取资料"] = [
                {"序号": i, "名称": f["name"], "版本": f.get("version", 1)}
                for i, f in enumerate(files, 1)
            ]
            prior = db.execute(
                """SELECT prompt,result FROM agent_run WHERE room=? AND thread=? AND id<? AND status IN ('ready','applied','dismissed')
                                ORDER BY id DESC LIMIT 3""",
                (room, row["thread"], rid),
            ).fetchall()
            attachment = None
            selected = row["file"]
            reason = ""
            if row["intent"] == "delivery":
                book, reason = delivery_review.rulebook(materials, selected)
                selected = book["id"] if book else None
            if selected:
                file_info = db.execute(
                    "SELECT name,length(body) AS bytes FROM asset WHERE id=? AND workspace=?",
                    (selected, room),
                ).fetchone()
                if not file_info:
                    raise ValueError("引用的文件不在当前项目中。")
                if Path(file_info["name"]).suffix.lower() in READABLE:
                    attachment = selected_text(
                        db,
                        room,
                        selected,
                        by_id.get(selected, {}).get("version", 1),
                        delivery=row["intent"] == "delivery",
                    )
                else:
                    reason = "所选文件只能读取文件信息。请提供可读取正文的参赛章程。"
                    ctx["引用附件"] = {
                        "文件名": file_info["name"],
                        "字节数": file_info["bytes"],
                        "读取情况": "仅提供文件信息，未读取正文。",
                    }
        if not record(
            rid,
            "读取项目",
            f"{ctx['任务总数']} 项任务 · {ctx['文件版本数']} 个文件版本",
        ):
            return
        if attachment:
            ctx["选中资料"] = attachment
            if not record(
                rid,
                "读取资料",
                attachment["文件名"]
                + " v"
                + str(attachment["版本"])
                + " · "
                + str(len(attachment["摘录"]))
                + " 字摘录",
                source_file=selected,
            ):
                return
        elif selected and not record(
            rid,
            "引用文件",
            ctx["引用附件"]["文件名"] + " · 仅文件信息",
            source_file=selected,
            mode="metadata",
        ):
            return
        if row["intent"] == "ask":
            past = []
            for previous in reversed(prior):
                past.extend(
                    [
                        {"role": "user", "content": previous["prompt"][:260]},
                        {"role": "assistant", "content": previous["result"][:420]},
                    ]
                )
            if not record(rid, "调用模型", row["engine"]):
                return
            last_check = 0

            def stopped():
                nonlocal last_check
                if time.monotonic() - last_check < 0.4:
                    return False
                last_check = time.monotonic()
                with connection() as db:
                    return (
                        db.execute(
                            "SELECT status FROM agent_run WHERE id=?", (rid,)
                        ).fetchone()[0]
                        != "running"
                    )

            def progress(text):
                with connection(True) as db:
                    changed = db.execute(
                        "UPDATE agent_run SET result=? WHERE id=? AND status='running' AND result<>?",
                        (text, rid, text),
                    ).rowcount
                    if changed:
                        bump(db)
                if changed:
                    notify()

            reply, tasks, choice = agent_model.answer(
                row["prompt"], ctx, past, stopped, progress
            )
            if not row["file"] and 1 <= choice <= len(files):
                with connection() as db:
                    f = files[choice - 1]
                    ctx["选中资料"] = selected_text(
                        db, room, f["id"], f.get("version", 1)
                    )
                if not record(
                    rid,
                    "Agent 读取资料",
                    f["name"] + " v" + str(f.get("version", 1)),
                    source_file=files[choice - 1]["id"],
                ):
                    return
                ctx["可读取资料"] = []
                if not record(rid, "生成答复", "结合资料摘录完成回答"):
                    return
                reply, tasks, _ = agent_model.answer(
                    row["prompt"], ctx, past, stopped, progress
                )
        else:
            if not record(
                rid,
                "运行项目工具",
                "统计看板与版本" if row["intent"] == "summary" else "核对赛期和最终版",
            ):
                return
            reply, tasks = report(row["intent"], ctx)
            if row["intent"] == "delivery":
                if attachment:
                    clauses, missing = delivery_review.compare_clauses(
                        attachment, materials
                    )
                    reply = clauses + "\n\n" + reply
                    existing = {t["任务"] for t in ctx["任务"]}
                    tasks = list(
                        dict.fromkeys(t for t in missing + tasks if t not in existing)
                    )[:4]
                elif reason:
                    reply = reason + "\n\n" + reply
        finish(rid, "ready", reply, tasks)
    except Exception as exc:
        message = (
            str(exc)
            if type(exc) is ValueError
            and str(exc)
            in {
                "尚未连接语言模型。进度简报和交付检查可直接使用。",
                "模型返回的答复格式不完整，请重试。",
                "模型返回的任务格式不完整，请重试。",
                "PDF 无法提取文字，请选择文本版文件。",
                "文件中没有可读取的文字。",
                "Word 正文无法读取，请提供文本版章程。",
                "所选资料已不可用。",
            }
            else "运行失败，请检查模型连接或所选资料后重试。"
        )
        finish(rid, "failed", message, [])


def finish(rid, status, result, tasks):
    with connection(True) as db:
        if db.execute(
            "UPDATE agent_run SET status=?,result=?,tasks=? WHERE id=? AND status='running'",
            (status, result, dump(tasks), rid),
        ).rowcount:
            bump(db)
    notify()


def decide(db, room, rid, action, actor):
    run = db.execute(
        "SELECT * FROM agent_run WHERE id=? AND room=?", (rid, room)
    ).fetchone()
    if not run:
        raise NotFound("未找到该项目的运行。")
    target = {"apply": "applied", "dismiss": "dismissed", "cancel": "cancelled"}.get(
        action
    )
    if not target:
        raise BadRequest("无效操作。")
    if run["status"] == target:
        return
    if action == "cancel":
        if run["status"] not in ("queued", "running"):
            raise Conflict("运行状态已变化。")
        decision = actor + " 已停止本次运行"
    else:
        proposals = json.loads(run["tasks"])
        if run["status"] != "ready" or not proposals:
            raise Conflict("这批建议已处理或没有可写入的任务。")
        if action == "apply":
            work = json.loads(
                db.execute("SELECT data FROM workspace WHERE id=?", (room,)).fetchone()[
                    0
                ]
            )
            existing = {t["text"] for t in work["tasks"]}
            added = [{"text": t, "done": False} for t in proposals if t not in existing]
            work["tasks"].extend(added)
            db.execute("UPDATE workspace SET data=? WHERE id=?", (dump(work), room))
            decision = f"{actor} 已写入 {len(added)} 项任务"
        else:
            decision = actor + " 已略过建议"
    db.execute(
        "UPDATE agent_run SET status=?,decision=? WHERE id=?", (target, decision, rid)
    )
    bump(db)


def recover():
    with connection(True) as db:
        if db.execute(
            "UPDATE agent_run SET status='failed',result='服务重启中断了上次运行，可重新发起。' WHERE status='running'"
        ).rowcount:
            bump(db)
        queued = [
            r[0]
            for r in db.execute(
                "SELECT id FROM agent_run WHERE status='queued' ORDER BY id"
            )
        ]
    for rid in queued:
        pool.submit(execute, rid)
