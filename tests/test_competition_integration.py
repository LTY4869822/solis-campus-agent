"""Exercise the two applications over loopback with disposable accounts and data."""
import json
import os
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from werkzeug.serving import WSGIRequestHandler, make_server
from werkzeug.wrappers import Response

import competition_bridge
import server as fieldwork
import solis_server
import solis_store
import solis_tools
import storage
from solis_runtime import review_evidence


class Quiet(WSGIRequestHandler):
    def log(self, *args):
        pass


class CompetitionWorkspace(unittest.TestCase):
    def host(self, app):
        http = make_server("127.0.0.1", 0, app, threaded=True, request_handler=Quiet)
        threading.Thread(target=http.serve_forever, daemon=True).start()
        self.addCleanup(http.server_close)
        self.addCleanup(http.shutdown)
        return http.server_port

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(storage, "DATA", root))
        self.enterContext(patch.object(solis_store, "DATA", root))
        storage.setup()
        solis_store.setup()
        self.native_port = self.host(fieldwork.app)
        self.enterContext(patch.dict(os.environ, SOLIS_COMPETITION_PORT=str(self.native_port)))
        event = storage.BY_ID["c20"]
        self.notice = "https://example.edu/survey"
        self.dates = {"groups":{group:{"end":day,"edition":"第十七届","url":self.notice}
                                for group,day in [("college","2026-10-31"),("graduate","2026-11-15")]}}
        stamp = storage.now()
        with storage.connection(True) as db:
            db.execute("INSERT INTO monitor(url,checked,success,health,dates) VALUES(?,?,?,?,?)",
                       (event["url"],stamp,stamp,"已同步",json.dumps(self.dates)))


class CompetitionIntegration(CompetitionWorkspace):
    def test_login_scope_official_evidence_and_old_service(self):
        native = fieldwork.app.test_client()
        self.assertEqual(native.post("/api/auth/register", json={"name":"小林","password":"test-student-password"}).status_code,200)
        for command in [dict(op="bookmark",event="c01",value=True),dict(op="participate",event="c20")]:
            self.assertEqual(native.post("/api/command",json=command).status_code,200)
        token = native.get_cookie("fw_session").value
        student, guest = (solis_server.app.test_client() for _ in range(2))
        student.set_cookie("fw_session",token)
        for who, rid in [(student,"student"),(guest,"guest")]:
            who.get("/api/agent")
            dashboard = who.get("/api/competition").json
            self.assertEqual(dashboard["planned"], ["c20"] if who is student else [])
            self.assertEqual(dashboard["saved"], ["c01"] if who is student else [])
            self.assertNotIn("state",dashboard)
            self.assertEqual(len(dashboard["events"]),len(storage.CATALOG))
            payload = dict(chat=rid,id=rid,prompt="看看我的竞赛",mode="标准模式",context={},
                           competition={"saved":["c01"],"planned":["c01"]})
            with patch.object(solis_server,"worker"), patch.object(solis_server,"cli",return_value="test"):
                self.assertEqual(who.post("/api/runs",json=payload,headers={"X-Solis-Request":"1"}).status_code,202)
        with patch.object(solis_tools,"RUN","guest"):
            self.assertIn("登录",solis_tools.search_competitions(scope="planned")["status"])
        with patch.object(solis_tools,"RUN","student"):
            self.assertEqual([e["id"] for e in solis_tools.search_competitions(scope="saved")["events"]],["c01"])
            result = solis_tools.search_competitions("市",scope="planned")
        self.assertEqual(result["matched"],1)
        dates = result["events"][0]["deadlines"]
        self.assertEqual(dates["registration-college"]["day"],"2026-10-31")
        self.assertEqual(dates["registration-graduate"]["day"],"2026-11-15")
        self.assertTrue(dates["registration-graduate"]["confirmed"])
        sources = student.get("/api/chats/student/panel").json["sources"]
        self.assertEqual(len(sources),2)
        for source in sources:
            self.assertEqual(source["url"],self.notice)
            self.assertEqual(source["kind"],"catalog")
            detail = "/api/sources/"+str(source["id"])
            self.assertIn("第十七届",student.get(detail).json["content"])
            self.assertEqual(guest.get(detail).status_code,404)
        self.assertTrue(review_evidence("student",f"[公告]({self.notice})",True)[1])
        self.assertFalse(review_evidence("guest",f"[公告]({self.notice})",True)[1])
        with solis_store.database() as db:
            self.assertNotIn(token,db.execute("SELECT input FROM run WHERE id='student'").fetchone()[0])
        def legacy(env, start):
            if env["PATH_INFO"] == "/api/solis/competition":
                return Response(status=404)(env,start)
            return fieldwork.app(env,start)
        current = competition_bridge.snapshot(token)
        with patch.dict(os.environ, SOLIS_COMPETITION_PORT=str(self.host(legacy))):
            older = competition_bridge.snapshot(token)
            self.assertEqual(older,current)
            self.assertEqual(competition_bridge.snapshot(token,personal_only=True),current | {"events":[]})
            self.assertIsNone(competition_bridge.snapshot("expired")["account"])

    def test_service_ownership(self):
        self.assertIsNone(competition_bridge.serve_if_needed())
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port = sock.getsockname()[1]
        with patch.dict(os.environ,SOLIS_COMPETITION_PORT=str(port)), patch.object(fieldwork,"monitor_loop") as monitor, patch.object(fieldwork.project_agent,"recover") as recover:
            service = competition_bridge.serve_if_needed()
            try:
                self.assertEqual(len(competition_bridge.snapshot()["events"]),len(storage.CATALOG))
                self.assertIsNone(competition_bridge.serve_if_needed())
                recover.assert_called_once()
                monitor.assert_called_once()
            finally:
                service.task_dispatcher.shutdown()
                service.close()
