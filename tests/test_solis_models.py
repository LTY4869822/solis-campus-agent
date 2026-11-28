"""Run an actual Pydantic AI child against a deterministic loopback Chat Completions service."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import solis_models
import solis_runtime
import solis_server
import solis_store
import solis_tools

HEADERS = {"X-Solis-Request":"1"}


class ScriptedModel(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        model = request["model"]
        self.server.called.set()
        if model == "denied":
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b'{"error":{"message":"fixture credential rejected"}}')
            return
        if model == "slow":
            self.server.release.wait(20)
        replies = [m for m in request["messages"] if m["role"]=="tool"]
        message = {"role":"assistant","content":"任务已完成"}
        if model == "ungrounded":
            message["content"]="明天截止，立即报名 [报名](https://example.invalid/apply)"
        if model == "retry":
            calls = [
                ("summarize_csv",{"file_id":"upload-r1","value_column":"wrong"}),
                ("summarize_csv",{"file_id":"upload-r1","value_column":"minutes"}),
                ("write_artifact",{"filename":"sum.txt","content":"60"}),
            ]
            if len(replies) < len(calls):
                name, args = calls[len(replies)]
                message = {"role":"assistant","content":None,"tool_calls":[{"id":"call"+str(len(replies)),
                           "type":"function","function":{"name":name,"arguments":json.dumps(args)}}]}
        raw = json.dumps({"id":"eval","created":1,"object":"chat.completion","model":model,
                          "choices":[{"index":0,"finish_reason":"tool_calls" if "tool_calls" in message else "stop",
                                      "message":message}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(raw)))
        self.end_headers()
        try:
            self.wfile.write(raw)
        except OSError:
            pass


class ConfigAndMemoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for module in (solis_store,solis_server):
            patcher = patch.object(module,"DATA",Path(temp.name))
            patcher.start()
            self.addCleanup(patcher.stop)
        solis_store.setup()
        self.client = solis_server.app.test_client()
        self.client.get("/api/agent")
        self.owner = self.client.get_cookie("solis_local").value
        self.addCleanup(lambda: solis_models.save_choice(self.owner,{"provider":"codex"}))

    def configure(self,endpoint,model,key=""):
        return self.client.post("/api/model",json=dict(provider="compatible",endpoint=endpoint,model=model,key=key),headers=HEADERS)

    def test_delivery_checks_do_not_count_input_formats_or_unrelated_constraints(self):
        self.assertEqual(solis_runtime.delivery_gaps("missing","导出 report.xlsx，数据来自 input.csv，不要联网"),[".xlsx 文件"])
        self.assertEqual(solis_runtime.delivery_gaps("missing","不要生成 report.xlsx"),[])
        self.assertTrue(solis_runtime.needs_live_sources("本周有哪些黑客松？",attachment=True))
        self.assertFalse(solis_runtime.needs_live_sources("只看附件，本周有哪些黑客松？",attachment=True))

    def test_secrets_scoped_to_owner_and_endpoint(self):
        endpoint = "https://example.com/v1"
        self.assertEqual(self.configure(endpoint,"model","fixture-secret").status_code,200)
        self.assertTrue(self.configure(endpoint,"model2").json["hasKey"])
        self.assertEqual(self.configure("https://elsewhere.example/v1","other").status_code,400)
        self.assertEqual(self.configure("http://example.com","model","key").status_code,400)
        self.assertEqual(self.configure("https://u:p@example.com","model","key").status_code,400)
        self.assertNotIn(b"fixture-secret",self.client.get("/api/agent").data)
        guest = solis_server.app.test_client()
        self.assertEqual(guest.get("/api/agent").json["config"]["provider"],"codex")
        with solis_store.database() as db:
            self.assertNotIn("fixture-secret",repr([tuple(r) for r in db.execute("SELECT * FROM model_config")]))

    def test_explicit_memory_and_opt_out(self):
        prompt="请记住我周三练习矩阵"
        def seed(rid,enabled):
            with solis_store.database(True) as db:
                db.execute("INSERT INTO run(id,owner,chat,status,input) VALUES(?,?,?,'running',?)",
                           (rid,self.owner,rid,json.dumps({"prompt":prompt,"context":{"memoryEnabled":enabled}})))
        seed("one",True)
        with patch.object(solis_tools,"RUN","one"):
            with self.assertRaises(ValueError): solis_tools.remember_preference("猜测的身份")
            solis_tools.remember_preference("我周三练习矩阵")
        seed("two",False)
        with patch.object(solis_tools,"RUN","two"):
            self.assertEqual(solis_tools.read_context()["saved_memories"],[])
            with self.assertRaises(ValueError): solis_tools.remember_preference("我周三练习矩阵")
        row=self.client.get("/api/memories").json[0]
        other=solis_server.app.test_client()
        other.get("/api/agent")
        self.assertEqual(other.get("/api/memories").json,[])
        url="/api/memories/"+str(row["id"])+"/forget"
        self.assertEqual(other.post(url,json={},headers=HEADERS).status_code,404)
        self.assertEqual(self.client.post(url,json={},headers=HEADERS).status_code,200)
        self.assertEqual(self.client.get("/api/memories").json,[])

    @unittest.skipUnless(solis_models.compatible_installed(),"Install the project's Pydantic AI dependency")
    def test_real_agent_loop_retry_stop_and_provider_failure(self):
        service=ThreadingHTTPServer(("127.0.0.1",0),ScriptedModel)
        service.called,service.release=threading.Event(),threading.Event()
        threading.Thread(target=service.serve_forever,daemon=True).start()
        self.addCleanup(service.server_close)
        self.addCleanup(service.shutdown)
        self.addCleanup(service.release.set)
        endpoint="http://127.0.0.1:"+str(service.server_port)+"/v1"
        def start(rid,model,prompt):
            self.assertEqual(self.configure(endpoint,model).status_code,200)
            resp=self.client.post("/api/runs",json={"id":rid,"chat":rid,"prompt":prompt,"mode":"快速回复","context":{},
                "attachment":{"name":"data.csv","text":"minutes\n25\n35\n"}},headers=HEADERS)
            self.assertEqual(resp.status_code,202,resp.json)
        def finish(rid):
            deadline=time.monotonic()+100
            while time.monotonic()<deadline:
                result=self.client.get("/api/runs/"+rid).json
                if result["status"] not in ("running","stopping"): return result
                time.sleep(.12)
            self.fail("Timed out waiting for "+rid)
        start("r1","retry","汇总附件，生成 sum.txt")
        result=finish("r1")
        self.assertEqual(result["status"],"completed",result)
        self.assertEqual([s["state"] for s in result["steps"] if s["label"]=="统计 CSV"],["failed","done"])
        self.assertEqual(self.client.get("/api/files/"+str(result["files"][0]["id"])+"?download=1").data,b"60")
        start("r2","denied","普通提问")
        result=finish("r2")
        self.assertEqual(result["status"],"failed")
        self.assertIn("密钥",result["reply"])
        start("r3","skip","生成 missed.docx")
        result=finish("r3")
        self.assertEqual(result["status"],"failed")
        self.assertEqual(result["files"],[])
        start("r5","ungrounded","最近有哪些实习岗位？")
        result=finish("r5")
        self.assertEqual(result["status"],"partial")
        self.assertNotIn("明天",result["reply"])
        self.assertEqual(result["files"],[])
        service.called.clear()
        start("r4","slow","普通提问")
        self.assertTrue(service.called.wait(60))
        self.client.post("/api/runs/r4/stop",json={},headers=HEADERS)
        self.assertEqual(finish("r4")["status"],"cancelled")

