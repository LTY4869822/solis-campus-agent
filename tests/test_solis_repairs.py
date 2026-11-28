"""Regressions from the product review, including real Fieldwork writes and the social pipeline."""
import json
import os
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch
import requests

import social_events
import solis_runtime
import solis_server
import solis_store
import solis_tools
import storage
import server
from test_competition_integration import CompetitionWorkspace


class ProductRegressions(CompetitionWorkspace):
    def setUp(self):
        super().setUp()
        self.client=solis_server.app.test_client()
        self.client.get("/api/agent")
        self.owner=self.client.get_cookie("solis_local").value
        self.seed("a","math")
        self.enterContext(patch.object(solis_tools,"RUN","a"))
        self.headers={"X-Solis-Request":"1"}

    def seed(self,rid,project):
        with solis_store.database(True) as db:
            data={"prompt":"核对两组的截止时间","context":{"projectId":project}}
            db.execute("INSERT INTO run(id,owner,chat,status,input) VALUES(?,?,?,'running',?)",
                       (rid,self.owner,rid,json.dumps(data)))

    def test_deadline_not_inferred_from_link(self):
        result=solis_tools.search_competitions("c20")
        self.assertEqual(result["matched"],1)
        reply,ok=solis_runtime.review_evidence("a",f"本科组 11 月 15 日，研究生组 10 月 31 日。[公告]({self.notice})",True)
        self.assertTrue(ok)
        college,graduate=reply.splitlines()[:2]
        self.assertIn("本科",college)
        self.assertIn("2026-10-31",college)
        self.assertIn("研究生",graduate)
        self.assertIn("2026-11-15",graduate)
        self.assertIn("solis-source:",college)
        with self.assertRaisesRegex(ValueError,"截止"):
            solis_tools.write_artifact("方案.docx","本科组：11 月 15 日；研究生组：10 月 31 日")
        scoped=solis_tools.search_competitions("c20",group="研究生",after="2026-11-01",before="2026-11-30")
        self.assertEqual(list(scoped["events"][0]["deadlines"]),["registration-graduate"])
        self.assertEqual(solis_tools.search_competitions("c20",group="本科",after="2026-11-01")["matched"],0)
        first=solis_tools.search_competitions(limit=1)
        self.assertEqual(first["next_offset"],1)
        self.assertNotEqual(first["events"][0]["id"],solis_tools.search_competitions(limit=1,offset=1)["events"][0]["id"])

    def test_download_and_project_version(self):
        prompt="把计划整理成两份 Word 文档"
        self.assertTrue(solis_runtime.delivery_gaps("a",prompt))
        self.assertTrue(solis_runtime.delivery_gaps("a","我需要一份 Word 文档"))
        self.assertFalse(solis_runtime.delivery_gaps("a","我不需要一份 Word 文档"))
        solis_tools.write_artifact("第一份.docx","第一版正文")
        self.assertTrue(solis_runtime.delivery_gaps("a",prompt))
        self.assertFalse(solis_runtime.delivery_gaps("a","帮我整理成一份可下载的 Word 文档"))
        solis_tools.write_artifact("第二份.docx","第二项正文")
        self.assertFalse(solis_runtime.delivery_gaps("a",prompt))
        version=self.client.get("/api/chats/a/panel").json["versions"][-1]["id"]
        url="/api/projects/math/materials"
        self.assertEqual(self.client.post(url,json={"kind":"version","id":version},headers=self.headers).status_code,200)
        solis_tools.write_artifact("第一份.docx","后来修改的正文")
        self.seed("b","math")
        with patch.object(solis_tools,"RUN","b"):
            shared=solis_tools.list_files()
            self.assertEqual(len(shared),1)
            self.assertEqual(solis_tools.read_file(shared[0]["id"])["text"],"第一版正文")
        self.seed("c","other")
        with patch.object(solis_tools,"RUN","c"):
            self.assertEqual(solis_tools.list_files(),[])
        other=solis_server.app.test_client()
        other.get("/api/agent")
        self.assertEqual(other.get(url).json,[])
        self.assertEqual(other.post(url,json={"kind":"version","id":version},headers=self.headers).status_code,404)
        self.client.post(url,json={"remove":self.client.get(url).json[0]["id"]},headers=self.headers)
        self.assertEqual(self.client.get(url).json,[])

    def test_plan_project_and_timed_reminder(self):
        fw=server.app.test_client()
        fw.post("/api/auth/register",json={"name":"林同学","password":"test-student-password"})
        token=fw.get_cookie("fw_session").value
        when=(datetime.now(timezone.utc)+timedelta(days=7)).replace(second=0,microsecond=0)
        remind=when-timedelta(days=3)
        with patch.dict(os.environ,SOLIS_FW_SESSION=token):
            for eid,project,rid in [("c20","math","a"),("c01","market","b"),("c20","market","c")]:
                if rid!="a":self.seed(rid,project)
                with patch.object(solis_tools,"RUN",rid):
                    solis_tools.join_competition(eid)
                    for _ in range(2):
                        solis_tools.add_tasks("contest",["交初稿"],eid,when.isoformat(),remind.isoformat())
                    self.assertEqual(solis_runtime.action_gaps(rid,"请把比赛加入参赛计划，提前三天提醒我"),[])
        state=fw.get("/api/state").json["state"]
        self.assertEqual(set(state["projects"]),{"c20","c01"})
        self.assertEqual(len(state["notes"]),3)
        tasks=self.client.get("/api/tasks/contest").json
        self.assertEqual({r["project_key"] for r in tasks},{"math","market"})
        self.assertEqual(len(tasks),3)
        key=tasks[0]["id"]
        alarm=self.client.get(f"/api/tasks/{key}/calendar")
        self.assertIn(b"BEGIN:VALARM",alarm.data)
        self.assertIn(remind.strftime("%Y%m%dT%H%M%SZ").encode(),alarm.data)
        with solis_store.database(True) as db: db.execute("UPDATE task SET remind_at='2000-01-01T00:00:00+00:00' WHERE id=?",(key,))
        self.assertEqual(self.client.get("/api/reminders").json[0]["id"],key)
        self.client.post(f"/api/reminders/{key}/dismiss",json={},headers=self.headers)
        self.assertEqual(self.client.get("/api/reminders").json,[])

    def test_source_ingestion_and_withdrawal(self):
        title="《全国大学生设计大赛》报名通知"
        ts=int(time.time())
        feeds=[("x","测试 X","rss","test-x"),("wechat","测试公众号","rss","test-wx"),("douyin","测试抖音","rss","test-dy")]
        links=["https://x.com/a/status/1","https://mp.weixin.qq.com/s/1","https://www.douyin.com/video/1"]
        for source,link in zip(feeds,links):
            items=[(title,"面向大学生，现已开放报名。",link,ts),
                   ("大学生设计大赛获奖公示","报名结束",link+"old",ts),
                   ("小学数学竞赛报名通知","仅限中小学生",link+"kids",ts)]
            with patch.object(social_events,"fetch",return_value=(items,"")):
                social_events.poll(source,0)
                social_events.poll(source,0)
        page=self.client.get("/api/competition/discoveries?category=艺术与设计").json
        self.assertEqual(len(page["events"]),1)
        self.assertEqual(len(page["events"][0]["sources"]),3)
        self.assertEqual(solis_tools.search_social_events(platform="x")["events"][0]["sources"][0]["url"],links[0])
        with patch.object(social_events,"fetch",return_value=([("全国大学生设计大赛报名已结束","",links[0],ts)],"")):
            social_events.poll(feeds[0],0)
        self.assertEqual(social_events.listing(platform="x")["events"],[])

    def test_registration_cutoff_and_specific_category(self):
        notice="参赛对象为全日制在校本科生、研究生。\n报名时间：2026年11月17日―12月16日。"
        self.assertEqual(social_events.classify("全国大学生能源经济学术创意大赛报名通知",notice)[1],"商业与社会科学")
        self.assertEqual(social_events.classify("全国大学生嵌入式芯片创新设计竞赛",notice)[1],"工程与科技")
        self.assertEqual(social_events.registration_end(notice),"2026-12-16")
        self.assertEqual(social_events.registration_end("大赛官网报名时间：2026年9月1日—11月30日。校内报名截止日期：2026年10月30日。"),"2026-10-30")
        self.assertEqual(social_events.registration_end("2027年2月20日举办决赛。报名请咨询学校。"),"")
        self.assertEqual(social_events.registration_end("已报名同学的作品提交截止时间是2027年2月20日。"),"")
        self.assertEqual(social_events.registration_end("报名时间：2026年12月1日至1月20日"),"2027-01-20")
        post="全国大学生计算机应用能力与数字素养大赛报名通知"
        url="https://pec.xjtu.edu.cn/info/1191/5543.htm"
        source=("organizer","西安交大","campus","test")
        with patch.object(social_events,"fetch",return_value=([(post,"各高校在校生可以报名。报名时间：2026年9月1日—2026年11月18日。",url,int(time.time()))],"")):
            social_events.poll(source,0)
        with patch.object(social_events,"china_today",return_value="2026-11-18"):
            self.assertEqual(social_events.listing()["events"][0]["end_day"],"2026-11-18")
        with patch.object(social_events,"china_today",return_value="2026-11-19"):
            self.assertEqual(social_events.listing()["events"],[])

    def test_campus_notice_inside_layout_table(self):
        root="https://jwc.shnu.edu.cn/17030/"
        url="https://jwc.shnu.edu.cn/notice/"
        name="全国大学生能源经济学术创意大赛报名通知"
        html='<table><tr><td><div class="wp_articlecontent"><p>本次比赛面向全日制在校本科生。</p><p><span>报名时间：</span><b>2026 年 11 月 17 日</b>―<b>12 月 16 日</b></p></div></td></tr></table>'.encode()
        entries={url:{"title":name,"published":int(time.time())}}
        with patch("monitor.allowed",return_value=True),patch("monitor.parse_page",return_value=("",[],entries)),patch("monitor.request",side_effect=[(200,b"",{},root),(200,html,{},url)]):
            posts,_=social_events.fetch(("organizer","上海师大","campus",root),"")
        self.assertEqual(social_events.registration_end(posts[0][1]),"2026-12-16")
        self.assertIn("全日制在校本科生",social_events.classify(*posts[0][:2])[2])

    def test_feed_and_official_api_transport(self):
        rss=b'<rss><channel><item><title>Contest</title><link>https://x.com/demo/status/10</link><description>Apply</description><pubDate>Wed, 25 Nov 2026 01:00:00 GMT</pubDate></item></channel></rss>'
        atom=b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Contest</title><link href="https://x.com/demo/status/10"/><summary>Apply</summary><updated>2026-11-25T01:00:00Z</updated></entry></feed>'
        self.assertEqual(social_events.read_feed(rss),social_events.read_feed(atom))
        def response(data):
            r=Mock()
            r.json.return_value=data
            return r
        x=("x","测试","x","https://api.x.com/2/tweets/search/recent")
        dy=("douyin","测试","douyin","https://open.douyin.com/video/list/")
        pages=[{"data":[{"id":"120","text":"University hackathon","created_at":"2026-11-25T01:00:00Z"}],"meta":{"next_token":"second"}},
               {"data":[{"id":"110","text":"College competition"}],"meta":{}}]
        args=[]
        def transport(url,headers,params,timeout):
            args.append((dict(headers),dict(params)))
            return response(pages[len(args)-1])
        with patch.dict(os.environ,SOLIS_X_BEARER_TOKEN="fixture"),patch.object(social_events.requests,"get",side_effect=transport):
            results,cursor=social_events.fetch(x,"100")
        self.assertEqual(cursor,"120")
        self.assertEqual([r[2].rsplit("/",1)[-1] for r in results],["120","110"])
        self.assertEqual(args[0][0],{"Authorization":"Bearer fixture"})
        self.assertEqual(args[1][1]["since_id"],"100")
        self.assertEqual(args[1][1]["next_token"],"second")
        pages=[{"data":{"list":[{"create_time":120,"title":"报名","share_url":"https://www.douyin.com/video/12"}],"cursor":200,"has_more":True}},
               {"data":{"list":[{"create_time":95,"title":"上期","share_url":"https://www.douyin.com/video/9"}],"cursor":300,"has_more":True}}]
        args=[]
        with patch.dict(os.environ,SOLIS_DOUYIN_ACCESS_TOKEN="fixture",SOLIS_DOUYIN_OPEN_ID="test-user"),patch.object(social_events.requests,"get",side_effect=transport):
            results,cursor=social_events.fetch(dy,"100")
        self.assertEqual(cursor,"120")
        self.assertEqual(len(results),2)
        self.assertEqual(args[0][0],{"access-token":"fixture"})
        self.assertEqual(args[1][1]["cursor"],200)
        self.assertEqual(args[1][1]["open_id"],"test-user")
        limited=requests.Response()
        limited.status_code=429
        limited.headers["Retry-After"]="901"
        with patch.object(social_events,"fetch",side_effect=requests.HTTPError(response=limited)) as fetch:
            social_events.poll(x,0)
            social_events.poll(x,0)
            self.assertEqual(fetch.call_count,1)
        with solis_store.database() as db:
            row=db.execute("SELECT retry,checked,status FROM social_check WHERE source=?",(social_events.source_id(x),)).fetchone()
            self.assertGreaterEqual(row["retry"]-row["checked"],901)
            self.assertEqual(row["status"],"来源限流")
