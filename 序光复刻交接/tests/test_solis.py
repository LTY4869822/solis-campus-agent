import base64
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from docx import Document
from openpyxl import load_workbook

import solis_server
import solis_store
import solis_tools
from solis_runtime import Turn, evidenced_reply, needs_live_sources


class SolisExecutionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patches = (patch.object(solis_store, "DATA", Path(temp.name)),
                   patch.object(solis_tools, "RUN", "run-a"))
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        solis_store.setup()
        self.client = solis_server.app.test_client()
        self.client.get("/api/agent")
        owner = self.client.get_cookie("solis_local").value
        payload = {"attachment":{"name":"hours.csv","text":"course,minutes\na,35\na,25\nb,40\n"},
                   "context":{"profile":"example"}}
        with solis_store.database(True) as db:
            db.execute("INSERT INTO run(id,owner,chat,status,input) VALUES(?,?,?,'running',?)",
                       ("run-a",owner,"chat-a",solis_store.encode(payload)))

    def test_aggregate_and_download_real_workbook(self):
        source = solis_tools.list_files()[0]
        result = solis_tools.summarize_csv(source["id"],"minutes","course")
        self.assertEqual(result["groups"]["a"]["sum"],"60")
        solis_tools.write_artifact("report.xlsx","Course,Minutes\na,60\nb,40")
        run = self.client.get("/api/runs/run-a").json
        file_url = "/api/files/"+str(run["files"][0]["id"])
        binary = self.client.get(file_url+"?download=1").data
        sheet = load_workbook(io.BytesIO(binary)).active
        self.assertEqual(sheet["B2"].value,60)
        self.assertEqual(sheet["B3"].value,40)
        guest = solis_server.app.test_client()
        guest.get("/api/agent")
        self.assertEqual(guest.get(file_url).status_code,404)
        self.assertEqual(guest.get("/api/runs/run-a").status_code,404)

    def test_editable_word_and_roundtrip_attachment(self):
        solis_tools.write_artifact("plan.docx","# 学习计划\n- 复盘错题")
        url="/api/files/"+str(self.client.get("/api/runs/run-a").json["files"][0]["id"])
        raw = self.client.get(url+"?download=1").data
        self.assertEqual(Document(io.BytesIO(raw)).paragraphs[0].text,"学习计划")
        result=self.client.post("/api/attachment",json={"name":"plan.docx","base64":base64.b64encode(raw).decode()},
                                headers={"X-Solis-Request":"1"})
        self.assertIn("复盘错题",result.json["text"])

    def test_panel_versions_sources_and_access(self):
        headers = {"X-Solis-Request":"1"}
        base = "/api/chats/chat-a"
        self.assertEqual(self.client.post(base+"/sources",json={"url":"file:///disk"},headers=headers).status_code,400)
        link = {"url":"https://example.edu/course","note":"提交两份报告"}
        sid = self.client.post(base+"/sources",json=link,headers=headers).json["id"]
        self.assertEqual(self.client.post(base+"/sources",json=link,headers=headers).json["id"],sid)
        self.assertFalse(self.client.get(base+"/panel").json["sources"][0]["consulted"])
        self.assertIn(link["note"],solis_tools.read_file("link-"+str(sid))["text"])
        solis_tools.summarize_csv("upload-run-a","minutes")
        solis_tools.write_artifact("计划.md","第一次")
        f = self.client.get("/api/runs/run-a").json["files"][0]["id"]
        solis_tools.read_file("artifact-"+str(f))
        solis_tools.write_artifact("计划.md","第二次")
        solis_tools.write_artifact("计划.md","第二次")
        solis_tools.add_tasks("study",["交报告"])
        panel = self.client.get(base+"/panel").json
        self.assertEqual(len(panel["versions"]),2)
        latest,first = panel["versions"]
        self.assertEqual(latest["previous"],first["id"])
        path = "/api/versions/"+str(latest["id"])
        self.assertIn("-第一次\n+第二次",self.client.get(path).json["diff"])
        self.assertEqual(self.client.get("/api/versions/"+str(first["id"])+"?download=1").data.decode(),"第一次")
        self.assertEqual(panel["tasks"][0]["title"],"交报告")
        self.assertTrue(all(s["consulted"] for s in panel["sources"]))
        frozen = next(s for s in panel["sources"] if s["kind"]=="version")
        detail = "/api/sources/"+str(frozen["id"])
        self.assertEqual(self.client.get(detail).json["content"],"第一次")
        self.assertEqual(self.client.get(detail).json["reads"][0]["id"],"run-a")
        guest = solis_server.app.test_client()
        guest.get("/api/agent")
        self.assertEqual(guest.get(base+"/panel").json,{"tasks":[],"sources":[],"versions":[]})
        self.assertEqual(guest.get(path).status_code,404)
        self.assertEqual(guest.get(detail).status_code,404)

    def test_existing_artifact_is_imported_once_as_snapshot(self):
        with solis_store.database(True) as db:
            db.execute("INSERT INTO artifact(run,name,content) VALUES('run-a','历史.md','已有正文')")
        solis_store.setup()
        solis_store.setup()
        versions = self.client.get("/api/chats/chat-a/panel").json["versions"]
        self.assertEqual(len(versions),1)
        self.assertTrue(versions[0]["baseline"])
        self.assertEqual(self.client.get("/api/versions/"+str(versions[0]["id"])).json["diff"],"")

    def test_research_steps_and_verified_source_are_run_scoped(self):
        turn=Turn("run-a")
        turn.event({"type":"turn.started"})
        turn.event({"type":"item.completed","item":{"type":"agent_message","id":"intro","text":"我将查阅主办方页面。"}})
        turn.event({"type":"item.started","item":{"type":"web_search","id":"w1","action":{"type":"other"}}})
        state=self.client.get("/api/runs/run-a").json
        self.assertEqual(state["steps"][-1]["state"],"active")
        url="https://example.edu/hack"
        for ref,item_id in [("turn0search0","w1"),("turn1view0","w2")]:
            turn.event({"type":"item.completed","item":{"type":"web_search","id":item_id,
                "action":{"type":"other"},"results":[{"type":"text_result","ref_id":ref,
                "url":url,"title":"Hack","snippet":"活动页"}]}})
        self.assertEqual(evidenced_reply("run-a","可查看 citeturn1view0",True),"可查看 [Hack]("+url+")")
        sources=self.client.get("/api/chats/chat-a/panel").json["sources"]
        self.assertTrue(any(s["kind"]=="web" and s["url"]==url and s["consulted"] for s in sources))
        self.assertNotIn("example.invalid",evidenced_reply("run-a","[报名](https://example.invalid/date)",True))
        self.assertNotIn("明天截止",evidenced_reply("missing","明天截止",True))
        self.assertTrue(needs_live_sources("帮我查一下最近有什么黑客松"))
        self.assertFalse(needs_live_sources("只看附件，查最近的黑客松",True))

    def test_cancelled_run_cannot_write_and_tasks_are_scoped(self):
        solis_tools.add_tasks("study",["review"])
        solis_tools.add_tasks("study",["review"])
        rows=self.client.get("/api/tasks/study").json
        self.assertEqual(len(rows),1)
        guest = solis_server.app.test_client()
        guest.get("/api/agent")
        self.assertEqual(guest.get("/api/tasks/study").json,[])
        self.assertEqual(guest.post("/api/tasks/"+str(rows[0]["id"]),json={"done":True},
                                    headers={"X-Solis-Request":"1"}).status_code,404)
        self.client.post("/api/runs/run-a/stop",json={},headers={"X-Solis-Request":"1"})
        with self.assertRaises(ValueError):
            solis_tools.write_artifact("late.txt","late")
        self.assertEqual(len(self.client.get("/api/runs/run-a").json["files"]),0)


if __name__=="__main__":
    unittest.main()
