"""Share Fieldwork's existing competition service with Solis on the same computer."""
import errno
import os
import socket
import threading
from datetime import datetime, timedelta, timezone

import requests


def port():
    return int(os.environ.get("SOLIS_COMPETITION_PORT", "8765"))


def project_catalog(events, name, saved, planned, today):
    fields = ("id", "name", "alias", "cat", "type", "home", "url", "deadlines", "checked", "health")
    return {"events":[{k:e.get(k) for k in fields} for e in events], "today":today,
            "account":name, "saved":list(saved), "planned":list(planned)}


def snapshot(session_token=None, *, personal_only=False, autostart=False):
    origin = f"http://127.0.0.1:{port()}"
    try:
        with requests.Session() as client:
            client.trust_env = False
            def get(path):
                r = client.get(origin + path, timeout=(1.2, 6), allow_redirects=False)
                if r.is_redirect:
                    raise ValueError("unexpected redirect")
                return r
            if session_token:
                # Identify the local service before sharing its own HttpOnly cookie.
                page = get("/")
                if not page.ok or "竞野 FIELDWORK" not in page.content.decode("utf-8", "replace"):
                    raise ValueError("unknown service")
                client.cookies.set("fw_session", session_token)
            response = get("/api/solis/competition" + ("?account=1" if personal_only else ""))
            if response.status_code == 404:
                # Already-running standalone releases expose the same catalog through /api/state.
                response = get("/api/state")
                response.raise_for_status()
                old = response.json()
                state = old["state"]
                return project_catalog([] if personal_only else old["events"], (old["user"] or {}).get("name"),
                                       state["saved"], state["projects"], old["today"])
            response.raise_for_status()
            data = response.json()
            if not isinstance(data["events"], list) or not isinstance(data["planned"],list):
                raise ValueError("invalid competition response")
            return data
    except requests.ConnectionError as exc:
        if autostart:
            serve_if_needed()
            return snapshot(session_token, personal_only=personal_only)
        raise ValueError("暂时无法连接竞野服务，请稍后重试。") from exc
    except (requests.RequestException, KeyError, ValueError, TypeError) as exc:
        raise ValueError("暂时无法连接竞野服务，请稍后重试。") from exc


def serve_if_needed():
    """Claim the legacy port first. Only its owner starts recovery and the monitor."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name == "nt":
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        listener.bind(("127.0.0.1", port()))
        listener.listen(128)
    except OSError as exc:
        listener.close()
        if exc.errno == errno.EADDRINUSE or getattr(exc, "winerror", None) in (10013,10048):
            return
        raise
    from waitress import create_server
    import server as fieldwork
    try:
        fieldwork.setup()
        fieldwork.project_agent.recover()
        service = create_server(fieldwork.app, sockets=[listener], threads=32,
                                max_request_body_size=fieldwork.app.config["MAX_CONTENT_LENGTH"])
    except BaseException:
        listener.close()
        raise
    threading.Thread(target=service.run,name="competition-http",daemon=True).start()
    threading.Thread(target=fieldwork.monitor_loop,name="official-monitor",daemon=True).start()
    return service


def write_plan(token, event, *, due_at="", title="", allow_join=True, item_key=""):
    if not token:
        raise ValueError("请先登录竞野，再从首页加入参赛计划。")
    account=snapshot(token,personal_only=True)
    if not account["account"]:
        raise ValueError("竞野登录已过期")
    origin=f"http://127.0.0.1:{port()}"
    with requests.Session() as client:
        client.trust_env=False
        client.cookies.set("fw_session",token)
        def command(**payload):
            try:
                response=client.post(origin+"/api/command",json={"event":event,**payload},timeout=8,allow_redirects=False)
                if not response.ok or not response.json().get("ok"):
                    raise ValueError("竞野未确认写入，请核对登录状态和赛事")
            except requests.RequestException as exc:
                raise ValueError("竞野未返回写入回执，可重试此任务。") from exc
        if event not in account["planned"]:
            if not allow_join: raise ValueError("该赛事尚未加入参赛计划，请先确认加入")
            command(op="participate")
        if due_at:
            local=datetime.fromisoformat(due_at).astimezone(timezone(timedelta(hours=8)))
            note={"date":local.date().isoformat(),"time":local.strftime("%H:%M"),"label":title}
            try:
                state=client.get(origin+"/api/state",timeout=8,allow_redirects=False)
                state.raise_for_status()
                existing=state.json()["state"]["notes"]
            except (requests.RequestException,KeyError,ValueError) as exc:
                raise ValueError("暂时无法读取竞野日历，可稍后重试。") from exc
            # Older versions assigned random IDs to notes written by any client.
            # A keyed note in another project must never satisfy this project's write.
            matching=[n for n in existing if n["event"]==event and all(n[k]==v for k,v in note.items())]
            if not any(not n["id"].startswith("solis-") or (item_key and n["id"].endswith("-"+item_key)) for n in matching):
                command(op="plan",solisKey=item_key,**note)
    if event not in snapshot(token,personal_only=True)["planned"]:
        raise ValueError("竞野尚未确认该参赛计划")
