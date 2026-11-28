"""Integration coverage using a temporary database, including distinct student sessions."""

import base64
import io
import json
import tempfile
import threading
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import monitor
import competition_feeds
import project_agent
import storage
from server import app


class PlatformTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = patch.object(storage, "DATA", Path(temp.name))
        self.data.start()
        self.addCleanup(self.data.stop)
        storage.setup()
        self.alice, self.bob, self.outsider = [app.test_client() for _ in range(3)]
        for client, name in zip(
            (self.alice, self.bob, self.outsider), ("林晓", "周宁", "许晴")
        ):
            response = client.post(
                "/api/auth/register",
                json={"name": name, "password": "a-private-password"},
            )
            self.assertEqual(response.status_code, 200)

    def cmd(self, client, op, expect=200, **data):
        reply = client.post("/api/command", json={"event": "ugnas", "op": op, **data})
        self.assertEqual(reply.status_code, expect, reply.get_json())

    def state(self, client):
        return client.get("/api/state").get_json()["state"]

    def team(self):
        self.cmd(
            self.alice,
            "create-team",
            title="山脊",
            role="设计",
            when="周末",
            note="一起完成作品",
            max=2,
        )
        return self.state(self.alice)["teams"][0]["id"]

    def test_agent_shared_review_scope_and_retry(self):
        room = self.team()
        self.cmd(self.bob, "join", team=room)
        url = "/api/agent/ugnas"
        payload = {
            "room": room,
            "token": "repeatable-request",
            "intent": "delivery",
            "prompt": "检查交付",
        }
        with patch.object(project_agent.pool, "submit") as queue:
            rid = self.alice.post(url, json=payload).get_json()["id"]
            self.assertEqual(self.alice.post(url, json=payload).get_json()["id"], rid)
            self.assertEqual(queue.call_count, 1)
            self.assertEqual(
                self.bob.post(
                    url, json=dict(payload, token="another-request-token")
                ).status_code,
                409,
            )
        project_agent.execute(rid)
        run = self.bob.get(url, query_string={"room": room}).get_json()[0]
        self.assertEqual(run["status"], "ready")
        self.assertTrue(run["tasks"])
        original = len(self.state(self.alice)["projects"]["ugnas"]["tasks"])
        self.cmd(self.outsider, "participate")
        for path in (url, url + "/" + str(rid)):
            self.assertEqual(
                self.outsider.post(
                    path, json=dict(payload, action="apply")
                ).status_code,
                409,
            )
        self.assertFalse(self.state(self.outsider)["projects"]["ugnas"]["agentRuns"])
        for actor in (self.bob, self.alice):
            self.assertEqual(
                actor.post(
                    url + "/" + str(rid), json={"room": room, "action": "apply"}
                ).status_code,
                200,
            )
        self.assertEqual(
            len(self.state(self.bob)["projects"]["ugnas"]["tasks"]),
            original + len(run["tasks"]),
        )
        self.assertEqual(
            self.bob.post(
                url + "/" + str(rid), json={"room": room, "action": "dismiss"}
            ).status_code,
            409,
        )
        for actor in (self.alice, self.bob):
            self.assertEqual(
                actor.post(
                    url + "/" + str(rid), json={"room": room, "action": "archive"}
                ).status_code,
                200,
            )
        versions = self.state(self.alice)["projects"]["ugnas"]["files"]
        self.assertEqual(len(versions), 1)
        self.assertIn("项目交付检查", self.bob.get(versions[0]["url"]).data.decode())
        self.assertEqual(self.outsider.get(versions[0]["url"]).status_code, 404)

    def test_agent_model_file_tool_and_cancellation(self):
        room = self.team()
        self.cmd(
            self.alice,
            "file",
            room=room,
            name="目标.md",
            base64=base64.b64encode("交付离线索引".encode()).decode(),
        )
        url = "/api/agent/ugnas"
        payload = {
            "room": room,
            "token": "agent-tool-run-1",
            "intent": "ask",
            "prompt": "根据目标拆解任务",
        }
        with patch.object(project_agent.pool, "submit"):
            rid = self.alice.post(url, json=payload).get_json()["id"]
        with patch.object(
            project_agent.agent_model,
            "answer",
            side_effect=[("读取资料", [], 1), ("完成离线索引", ["测试索引"], 0)],
        ) as model:
            project_agent.execute(rid)
            self.assertEqual(model.call_count, 2)
            self.assertIn("交付离线索引", model.call_args.args[1]["选中资料"]["摘录"])
        run = self.alice.get(url, query_string={"room": room}).get_json()[0]
        self.assertIn("Agent 读取资料", [s["tool"] for s in run["trace"]])
        work = self.state(self.alice)["projects"]["ugnas"]
        self.assertEqual(work["inputFiles"][0]["file"], work["files"][0]["id"])
        self.assertEqual(work["inputFiles"][0]["wasRead"], 1)
        self.alice.post(url + "/" + str(rid), json={"room": room, "action": "archive"})
        note = self.state(self.alice)["projects"]["ugnas"]["files"][-1]
        detail = self.alice.get(
            "/api/projects/ugnas/changes/" + note["id"], query_string={"room": room}
        ).json
        self.assertEqual(
            detail["origin"]["inputs"],
            [{"file": work["files"][0]["id"], "mode": "read"}],
        )
        with patch.object(project_agent.pool, "submit"):
            second = self.alice.post(
                url, json=dict(payload, token="agent-tool-run-2")
            ).get_json()["id"]
        self.alice.post(
            url + "/" + str(second), json={"room": room, "action": "cancel"}
        )
        project_agent.execute(second)
        self.assertEqual(
            self.alice.get(url, query_string={"room": room}).get_json()[0]["status"],
            "cancelled",
        )

    def test_delivery_cites_an_explicit_older_version_and_resolves_ambiguity(self):
        self.cmd(self.alice, "participate")
        room = self.state(self.alice)["projects"]["ugnas"]["room"]
        for name, clause in (
            ("章程.md", "第一条 必须提交《初选.pdf》。"),
            ("章程.md", "第二条 无需提交《初选.pdf》。"),
            ("补充参赛指南.md", "本次提交材料请咨询组委会。"),
        ):
            self.cmd(
                self.alice,
                "file",
                room=room,
                name=name,
                base64=base64.b64encode(clause.encode()).decode(),
            )
        files = self.state(self.alice)["projects"]["ugnas"]["files"]
        url = "/api/agent/ugnas"

        def ask(token, file=None):
            with patch.object(project_agent.pool, "submit"):
                payload = {
                    "room": room,
                    "prompt": "交付还缺什么？",
                    "token": token,
                    "file": file,
                }
                response = self.alice.post(url, json=payload)
                self.assertEqual(response.status_code, 202, response.json)
                rid = response.json["id"]
            project_agent.execute(rid)
            return self.alice.get(url, query_string={"room": room}).json[0]

        self.assertIn("多份不同的参赛规则", ask("delivery-ambiguous")["result"])
        old = ask("delivery-explicit-old", files[0]["id"])
        self.assertIn("v1", old["result"])
        self.assertIn("尚未找到同名文件《初选.pdf》", old["result"])
        self.assertEqual(
            [s["file"] for s in old["trace"] if s.get("mode") == "read"],
            [files[0]["id"]],
        )
        new = ask("delivery-explicit-new", files[1]["id"])
        self.assertNotIn("尚未找到同名文件《初选.pdf》", new["result"])
        self.assertNotIn("核对并准备初选.pdf", new["tasks"])

    def test_project_conversations_separate_context_and_restore_member_view(self):
        room = self.team()
        self.cmd(self.bob, "join", team=room)
        url = "/api/agent/ugnas"

        def run(thread, token, prompt):
            with patch.object(project_agent.pool, "submit"):
                reply = self.alice.post(
                    url, json=dict(room=room, thread=thread, token=token, prompt=prompt)
                )
            self.assertEqual(reply.status_code, 202, reply.json)
            return reply.json["id"]

        old = run(0, "original-prompt-key", "初始对话里的旧问题")
        with patch.object(
            project_agent.agent_model, "answer", return_value=("初始答复", [], 0)
        ):
            project_agent.execute(old)
        create_thread = dict(room=room, action="new", token="new-thread-retry")
        new = self.alice.post(url + "/threads", json=create_thread).json["id"]
        self.assertEqual(
            self.alice.post(url + "/threads", json=create_thread).json["id"], new
        )
        self.assertEqual(
            len(self.state(self.alice)["projects"]["ugnas"]["agentThreads"]), 2
        )
        self.assertEqual(self.state(self.alice)["projects"]["ugnas"]["agentRuns"], [])
        self.assertEqual(self.state(self.bob)["projects"]["ugnas"]["agentThread"], 0)
        rid = run(new, "second-thread-key", "设计展示页")
        with patch.object(
            project_agent.agent_model, "answer", return_value=("新答复", [], 0)
        ) as model:
            project_agent.execute(rid)
            self.assertEqual(model.call_args.args[2], [])
        view = self.state(self.alice)["projects"]["ugnas"]
        self.assertEqual(view["agentThreads"][0]["title"], "设计展示页")
        self.assertEqual([r["id"] for r in view["agentRuns"]], [rid])
        self.bob.post(
            url + "/threads", json=dict(room=room, action="select", thread=new)
        )
        self.assertEqual(self.state(self.bob)["projects"]["ugnas"]["agentThread"], new)
        self.assertEqual(
            self.alice.get(url, query_string=dict(room=room, thread=0)).json[0]["id"],
            old,
        )
        self.assertEqual(
            self.alice.get(url, query_string=dict(room=room, thread="abc")).status_code,
            400,
        )
        self.cmd(self.outsider, "participate")
        other = self.state(self.outsider)["projects"]["ugnas"]["room"]
        self.assertEqual(
            self.outsider.post(
                url + "/threads", json=dict(room=other, action="select", thread=new)
            ).status_code,
            404,
        )
        self.assertEqual(
            self.outsider.get(
                url, query_string=dict(room=other, thread=new)
            ).status_code,
            404,
        )

    def test_artifact_references_previews_and_local_folder(self):
        room = self.team()
        self.cmd(self.bob, "join", team=room)
        body = b"<html><h1>Fieldwork demo</h1></html>"
        self.cmd(
            self.bob,
            "file",
            room=room,
            name="demo.html",
            base64=base64.b64encode(body).decode(),
            chat=True,
        )
        f = self.state(self.alice)["projects"]["ugnas"]["files"][0]
        self.assertFalse(f["artifact"])
        for _ in range(2):
            self.cmd(self.alice, "pin-file", room=room, id=f["id"])
        self.cmd(self.alice, "share-file", room=room, id=f["id"])
        work = self.state(self.bob)["projects"]["ugnas"]
        self.assertEqual(len(work["files"]), 1)
        self.assertTrue(work["files"][0]["artifact"])
        self.assertEqual([c["file"] for c in work["chats"]], [0, 0])
        self.assertIn(
            "sandbox",
            self.bob.get(f["url"] + "/view").headers["Content-Security-Policy"],
        )
        self.assertIn(b"Fieldwork demo", self.bob.get(f["url"] + "/view").data)
        self.assertEqual(self.outsider.get(f["url"] + "/view").status_code, 404)
        self.cmd(self.outsider, "participate")
        private = self.state(self.outsider)["projects"]["ugnas"]["room"]
        self.cmd(self.outsider, "pin-file", room=private, id=f["id"], expect=404)
        self.cmd(self.outsider, "chat", room=private, text="个人项目", expect=409)
        with patch("workspace_files.subprocess.Popen") as manager:
            reply = self.alice.post(f["url"] + "/reveal", json={})
            self.assertEqual(reply.status_code, 200, reply.json)
            self.assertEqual(Path(reply.json["path"]).read_bytes(), body)
            self.assertTrue(
                Path(reply.json["path"]).is_relative_to(storage.DATA / "产物" / room)
            )
            self.assertEqual(manager.call_count, 1)
            self.assertEqual(
                self.alice.post(
                    f["url"] + "/reveal",
                    json={},
                    environ_overrides={"REMOTE_ADDR": "192.0.2.1"},
                ).status_code,
                403,
            )
            self.assertEqual(
                self.alice.post(
                    f["url"] + "/reveal",
                    json={},
                    headers={"X-Forwarded-For": "192.0.2.1"},
                ).status_code,
                403,
            )
            self.assertEqual(manager.call_count, 1)

    def test_collaboration_and_private_proof(self):
        self.cmd(self.bob, "participate")
        private = self.state(self.bob)["projects"]["ugnas"]["room"]
        self.cmd(self.bob, "task", room=private, text="个人调研")
        room = self.team()
        self.cmd(self.bob, "join", team=room)
        self.cmd(self.bob, "task", room=private, text="成员变化前的旧操作", expect=409)
        self.assertEqual(
            self.bob.get("/api/draft/ugnas").get_json()["tasks"][-1]["text"], "个人调研"
        )
        self.cmd(self.bob, "task", room=room, text="共用任务")
        self.cmd(self.alice, "stage", room=room, index=1, stage="done")
        self.cmd(self.alice, "chat", room=room, text="看一下新版本")
        for body in (b"first", b"second"):
            self.cmd(
                self.bob,
                "file",
                room=room,
                name="路演.txt",
                base64=base64.b64encode(body).decode(),
                chat=True,
            )
        proj = self.state(self.alice)["projects"]["ugnas"]
        self.assertTrue(proj["tasks"][1]["done"])
        self.assertEqual(len(proj["chats"]), 3)
        self.assertEqual([f["version"] for f in proj["files"]], [1, 2])
        old, new = proj["files"]
        self.assertEqual(self.alice.get(old["url"]).data, b"first")
        self.assertEqual(self.outsider.get(new["url"]).status_code, 404)
        self.cmd(self.alice, "final", room=room, id=new["id"])
        with self.bob.get("/api/final/ugnas") as reply:
            with zipfile.ZipFile(io.BytesIO(reply.data)) as archive:
                self.assertEqual(
                    [archive.read(n) for n in archive.namelist()], [b"second"]
                )
        self.assertEqual(self.outsider.get("/api/final/ugnas").status_code, 404)
        self.cmd(
            self.alice,
            "award",
            title="优秀奖",
            name="证书.pdf",
            base64=base64.b64encode(b"%PDF-1.4 proof").decode(),
        )
        self.cmd(self.alice, "work", title="校内原型", contribution="交互")
        proof = self.state(self.alice)["projects"]["ugnas"]["awards"][0]["file"]["url"]
        self.assertEqual(self.bob.get(proof).status_code, 404)
        self.assertEqual(self.alice.get(proof).status_code, 200)
        self.assertFalse(self.state(self.bob)["projects"]["ugnas"]["awards"])
        self.assertNotIn("个人调研", str(proj["tasks"]))

    def test_shared_sources_and_immutable_version_comparison(self):
        room = self.team()
        self.cmd(self.bob, "join", team=room)
        for url in ("https://EXAMPLE.org:443/spec", "https://example.org/spec"):
            self.cmd(
                self.alice,
                "source",
                room=room,
                title="提交要求",
                url=url,
                note="报告一页",
            )
        self.cmd(self.alice, "source", room=room, url="javascript:void(0)", expect=400)
        self.cmd(
            self.alice, "source", room=room, url="https://name@example.org", expect=400
        )
        sources = self.state(self.bob)["projects"]["ugnas"]["sources"]
        self.assertEqual(
            [(s["url"], s["author"]) for s in sources],
            [("https://example.org/spec", "林晓")],
        )
        with storage.connection() as db:
            ctx = project_agent.snapshot(db, room)
        self.assertIn("报告一页", str(ctx))
        for name, data in (
            ("提纲.md", b"A\nold"),
            ("提纲.md", b"A\nnew"),
            ("提纲.md", b"A\nnew"),
            ("model.zip", b"\x00\xff"),
        ):
            self.cmd(
                self.alice,
                "file",
                room=room,
                name=name,
                base64=base64.b64encode(data).decode(),
            )
        files = self.state(self.bob)["projects"]["ugnas"]["files"]

        def read(client, f, workspace=room):
            return client.get(
                "/api/projects/ugnas/changes/" + f["id"],
                query_string={"room": workspace},
            )

        v2 = read(self.bob, files[1]).json
        self.assertEqual(v2["previous"]["id"], files[0]["id"])
        self.assertIn("-old", v2["diff"]["lines"])
        self.assertIn("+new", v2["diff"]["lines"])
        self.assertNotEqual(v2["previous"]["sha256"], v2["current"]["sha256"])
        self.assertEqual(read(self.alice, files[2]).json["diff"]["mode"], "identical")
        self.assertEqual(read(self.alice, files[3]).json["diff"]["mode"], "binary")
        self.assertIsNone(read(self.alice, files[0]).json["previous"])
        self.cmd(self.outsider, "participate")
        other = self.state(self.outsider)["projects"]["ugnas"]
        self.assertNotIn("sources", other)
        self.assertEqual(read(self.outsider, files[1], other["room"]).status_code, 404)

    def test_atomic_last_seat(self):
        team = self.team()
        gate = threading.Barrier(2)

        def join(client):
            gate.wait(timeout=5)
            return client.post(
                "/api/command", json={"event": "ugnas", "op": "join", "team": team}
            ).status_code

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(
                sorted(pool.map(join, [self.bob, self.outsider])), [200, 409]
            )
        self.assertEqual(self.state(self.alice)["teams"][0]["have"], 2)

    def test_invite_to_an_advertised_role(self):
        room = self.team()
        self.cmd(self.bob, "seek", role="视觉设计", note="周末可合作")
        seeker = self.state(self.alice)["seekers"][0]["id"]
        self.cmd(self.outsider, "invite", seek=seeker, expect=404)
        self.cmd(self.alice, "invite", seek=seeker)
        self.assertEqual(self.state(self.bob)["invites"][0]["team"], room)
        self.assertFalse(self.state(self.outsider)["invites"])
        self.cmd(self.bob, "decline", team=room)
        self.assertFalse(self.state(self.bob)["invites"])
        self.cmd(self.alice, "invite", seek=seeker)
        self.cmd(self.bob, "join", team=room)
        self.assertFalse(self.state(self.alice)["invites"])
        self.assertFalse(self.state(self.alice)["seekers"])

    def test_personal_calendar_seeking_and_relogin(self):
        self.cmd(self.alice, "bookmark", value=True)
        self.cmd(self.alice, "participate")
        self.cmd(self.alice, "plan", date="2026-11-30", time="19:30", label="原型评审")
        self.cmd(self.alice, "seek", role="产品", note="周末可合作")
        state = self.state(self.alice)
        self.assertEqual(len(self.state(self.bob)["seekers"]), 1)
        self.assertFalse(self.state(self.bob)["notes"])
        self.cmd(self.bob, "remove-seek", id=state["seekers"][0]["id"])
        self.assertEqual(len(self.state(self.alice)["seekers"]), 1)
        self.cmd(self.alice, "remove-seek", id=state["seekers"][0]["id"])
        self.alice.post("/api/auth/logout", json={})
        self.cmd(self.alice, "participate", expect=401)
        self.alice.post(
            "/api/auth/login", json={"name": "林晓", "password": "a-private-password"}
        )
        self.assertEqual(self.state(self.alice)["saved"], ["ugnas"])
        self.assertEqual(self.state(self.alice)["notes"][0]["time"], "19:30")
        self.cmd(self.alice, "remove-plan", id=state["notes"][0]["id"])
        self.assertEqual(self.state(self.alice)["notes"], [])


class MonitorTest(unittest.TestCase):
    def test_deadlines_stay_scoped_and_retain_the_last_verified_change(self):
        from event_dates import record_deadlines

        blue = storage.BY_ID["blue-tech"]
        url = blue["url"]
        with (
            tempfile.TemporaryDirectory() as td,
            patch.object(storage, "DATA", Path(td)),
        ):
            storage.setup()
            dated = lambda day: {
                "tracks": {
                    "blue-tech": {
                        "end": day,
                        "delivery": day,
                        "endTime": day + "T12:00:00+08:00",
                        "url": url,
                    },
                    "blue-ip": {"end": "2027-02-01", "url": url},
                }
            }
            with storage.connection(True) as db:
                for day in ("2027-02-12", "2027-02-16", "2027-02-16"):
                    for eid in ("blue-tech", "blue-ip", "blue-design"):
                        record_deadlines(
                            db, storage.BY_ID[eid], dated(day), storage.now()
                        )
                # The organiser is reachable again but no longer publishes a date.
                db.execute(
                    "INSERT INTO monitor(url,success,checked,health,dates) VALUES(?,?,?,?,?)",
                    (url, storage.now(), storage.now(), "仅页面变更", "{}"),
                )
            events = {
                e["id"]: e for e in app.test_client().get("/api/state").json["events"]
            }
            registration = events["blue-tech"]["deadlines"]["registration"]
            self.assertFalse(registration["confirmed"])
            self.assertEqual(registration["scope"], blue["name"])
            self.assertEqual(events["blue-tech"]["dateScope"], blue["name"])
            self.assertEqual(
                (registration["previous"]["day"], registration["day"]),
                ("2027-02-12", "2027-02-16"),
            )
            self.assertEqual(
                events["blue-ip"]["deadlines"]["registration"]["day"], "2027-02-01"
            )
            self.assertIsNone(events["blue-design"]["deadlines"]["registration"])

    def test_public_portal_rechecks_notices_even_when_home_is_cached(self):
        url = storage.BY_ID["c45"]["url"]
        phase = [0]

        def fetch(target, home, extra=None):
            if target == url:
                return (200 if not phase[0] else 304), b"", {}, target
            if "lastRound" in target:
                payload = {
                    "groupName": "全国大学生物理实验竞赛"
                    if phase[0] < 3
                    else "另一场大赛"
                }
            elif "getWebsiteSetting" in target:
                payload = {
                    "groupName": "全国大学生物理实验竞赛",
                    "scheduleSetting": [{"name": "2026年9月5日-9月24日 正式报名"}],
                }
            else:
                payload = {
                    "records": [
                        {
                            "newsId": 13,
                            "newsTitle": "第十二届竞赛通知",
                            "newsInfo": "<p>版本" + str(min(phase[0], 1)) + "</p>",
                            "publishTime": "2026-09-02 10:00:00",
                        }
                    ]
                }
            return 200, json.dumps({"code": 0, "data": payload}).encode(), {}, target

        with (
            tempfile.TemporaryDirectory() as td,
            patch.object(storage, "DATA", Path(td)),
            patch.object(monitor, "allowed", return_value=True),
            patch.object(monitor, "request", side_effect=fetch),
        ):
            storage.setup()
            for i in range(4):
                phase[0] = i
                monitor.poll(url)
            with storage.connection() as db:
                result = db.execute(
                    "SELECT * FROM monitor WHERE url=?", (url,)
                ).fetchone()
                self.assertEqual(result["health"], "主办方公告与目录赛事不符")
                self.assertEqual(json.loads(result["dates"])["end"], "2026-09-24")
                rows = db.execute(
                    "SELECT title,published,url FROM news WHERE source=? ORDER BY id",
                    (url,),
                ).fetchall()
                self.assertEqual(len(rows), 2)
                self.assertIn("正文更新", rows[1]["title"])
                self.assertEqual(rows[0]["published"], "2026-09-02")
                self.assertTrue(rows[0]["url"].startswith("https://"))

    def test_public_sources_remain_independent_of_registration(self):
        event = storage.BY_ID["c39"]
        url = competition_feeds.directory_url(event)
        raw = json.dumps(
            {
                "code": 200,
                "data": {
                    "keyword": event["name"],
                    "list": [
                        {
                            "contest_name": "2026年中美青年创客大赛",
                            "contest_url": "vse/123",
                            "regist_start_time": 1777305600,
                            "regist_end_time": 1781193600,
                        },
                        {"contest_name": "其他创客赛", "contest_url": "vse/432"},
                        {
                            "contest_name": "中美青年创客大赛",
                            "contest_url": "https://other.example/vse/123",
                        },
                    ],
                },
            }
        ).encode()
        with (
            tempfile.TemporaryDirectory() as td,
            patch.object(storage, "DATA", Path(td)),
            patch.object(monitor, "allowed", return_value=True),
        ):
            storage.setup()
            with patch.object(monitor, "request", return_value=(200, raw, {}, url)):
                competition_feeds.poll_feed(url, [event], True)
                competition_feeds.poll_feed(url, [event], True)
            with patch.object(monitor, "request", return_value=(503, b"", {}, url)):
                self.assertGreater(competition_feeds.poll_feed(url, [event], True), 0)
            client = app.test_client()
            row = next(
                e
                for e in client.get("/api/state").json["events"]
                if e["id"] == event["id"]
            )
            self.assertFalse(row["open"])
            self.assertTrue(row["directory"]["success"])
            self.assertIn("503", row["directory"]["health"])
            news = client.get("/api/news/c39").json
            self.assertEqual(len(news), 1)
            self.assertEqual(news[0]["channel"], "平台收录")
            self.assertEqual(news[0]["ends"], "2026-06-12")

    def test_shared_competition_host_filters_each_event(self):
        with (
            tempfile.TemporaryDirectory() as td,
            patch.object(storage, "DATA", Path(td)),
        ):
            storage.setup()
            url = storage.BY_ID["c02"]["url"]
            with storage.connection(True) as db:
                for title in [
                    "全国大学生课外学术科技作品竞赛名单",
                    "中国大学生创业计划竞赛通知",
                    "另一场竞赛通知",
                ]:
                    db.execute(
                        "INSERT INTO news(source,url,title,kind,found,fingerprint,published,baseline) VALUES(?,?,?,?,?,?,?,?)",
                        (url, url, title, "公告", storage.now(), title, "", 0),
                    )
            client = app.test_client()
            self.assertEqual(
                [n["title"] for n in client.get("/api/news/c02").json],
                ["全国大学生课外学术科技作品竞赛名单"],
            )
            self.assertEqual(
                [n["title"] for n in client.get("/api/news/c03").json],
                ["中国大学生创业计划竞赛通知"],
            )

    def test_supported_dates_and_ambiguous_track(self):
        self.assertEqual(
            monitor.notice_title("作品提交公告 1506条阅读量 2026-11-11 16:31:51"),
            "作品提交公告",
        )
        year = monitor.datetime.now(monitor.CN).year + 1
        source = "https://www.mcm.edu.cn/"
        link = source + "notice"
        title = "全国大学生数学建模竞赛报名通知"
        content = f"报名时间：{year}年2月1日至2月28日 14:30。"
        date = monitor.article_window(source, link, title, content)
        self.assertEqual(date["endTime"], f"{year}-02-28T14:30:00+08:00")
        for name, body in (
            (title + "（某省赛区）", content),
            (title, content + content),
            (title, content.replace("14:30", "下午两点")),
        ):
            self.assertFalse(monitor.article_window(source, link, name, body))
        event = {
            "@type": "Event",
            "name": "HackMIT",
            "offers": {
                "name": "Hacker registration",
                "validFrom": "2027-02-01T10:00:00-05:00",
                "validThrough": "2027-02-28T18:00:00-05:00",
            },
        }
        html = lambda value: (
            '<script type="application/ld+json">' + json.dumps(value) + "</script>"
        )
        self.assertEqual(
            monitor.offer_dates(html(event), "https://hackmit.org/")["end"],
            "2027-03-01",
        )
        self.assertFalse(
            monitor.offer_dates(html([event, event]), "https://hackmit.org/")
        )
        atom = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Registration</title><link href="/notice"/><updated>2027-02-01T01:00:00Z</updated></entry></feed>'
        self.assertEqual(
            monitor.feed_notices(atom, source)[link]["published"], "2027-02-01"
        )

    def test_change_detection_across_cached_home_and_failure(self):
        url = "https://official.example/"
        article = url + "article"
        index = url + "news"
        main = (
            "<html><title>竞赛官网</title><body>"
            + "大学生竞赛服务 " * 20
            + '<a href="/news">通知公告</a></body></html>'
        ).encode()
        item = (
            "<html><title>公告</title><body>"
            + "主办方公告 " * 20
            + '<li><a href="/article">本届大学生竞赛报名公告与参赛说明</a>2026-11-25</li></body></html>'
        ).encode()
        phase = [0]

        def fetch(target, home, extra=None):
            if phase[0] == 3:
                raise monitor.requests.Timeout()
            if target == url:
                return (
                    (304, b"", {}, url)
                    if phase[0]
                    else (200, main, {"ETag": '"a"'}, url)
                )
            if target == index:
                return 200, item, {}, index
            return (
                200,
                f"<article>正式通知 第{min(phase[0], 1)}版</article>".encode(),
                {},
                article,
            )

        with (
            tempfile.TemporaryDirectory() as td,
            patch.object(storage, "DATA", Path(td)),
            patch.object(monitor, "allowed", return_value=True),
            patch.object(monitor, "request", side_effect=fetch),
        ):
            storage.setup()
            for step in range(4):
                phase[0] = step
                monitor.poll(url)
            with storage.connection() as db:
                rows = db.execute(
                    "SELECT * FROM news WHERE url=? ORDER BY id", (article,)
                ).fetchall()
                self.assertEqual(len(rows), 2)
                self.assertEqual(rows[0]["published"], "2026-11-25")
                self.assertIn("正文更新", rows[1]["title"])
                source = db.execute("SELECT * FROM monitor").fetchone()
                self.assertEqual(source["health"], "连接超时")
                self.assertTrue(source["success"])


if __name__ == "__main__":
    unittest.main()
