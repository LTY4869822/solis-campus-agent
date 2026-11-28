"""Exercise Solis's public run API with synthetic student data and an isolated database."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
import re
from pathlib import Path
import sys
import tempfile
import time
import uuid

from docx import Document
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
HEADERS = {"X-Solis-Request":"1"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=["codex","compatible"], required=True)
    parser.add_argument("--endpoint", default="")
    parser.add_argument("--model", default="")
    parser.add_argument("--key-env", help="Name of the environment variable containing this endpoint's key")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="solis-eval-") as work:
        os.environ["SOLIS_DATA"] = work
        import solis_server as server
        server.setup()
        def client():
            c = server.app.test_client()
            c.get("/api/agent")
            if args.provider == "compatible":
                resp = c.post("/api/model", json={"provider":"compatible","endpoint":args.endpoint,"model":args.model,
                              "key":os.environ.get(args.key_env,"") if args.key_env else ""}, headers=HEADERS)
                if resp.status_code != 200:
                    raise RuntimeError(resp.json["error"])
            return c

        def run(c, chat, prompt, attachment=None, memory=False):
            rid = uuid.uuid4().hex
            data = dict(id=rid, chat=chat, prompt=prompt, mode="标准模式", context={"memoryEnabled":memory}, attachment=attachment)
            started = time.monotonic()
            r = c.post("/api/runs", json=data, headers=HEADERS)
            if r.status_code != 202:
                raise RuntimeError(r.json["error"])
            while time.monotonic()-started < 630:
                result = c.get("/api/runs/"+rid).json
                if result["status"] not in ("running","stopping"):
                    result["seconds"] = round(time.monotonic()-started,1)
                    return result
                time.sleep(.5)
            raise TimeoutError(chat)

        def file(c, result, name):
            match = next((f for f in result["files"] if f["name"] == name),None)
            return c.get("/api/files/"+str(match["id"])+"?download=1").data if match else b""

        def grade(case, result, checks):
            checks = {"completed":result["status"]=="completed", **checks}
            return {"case":case, "passed":all(checks.values()), "checks":checks, "seconds":result["seconds"],
                    "tools":[s["label"] for s in result["steps"] if s["kind"] in ("tool","web_search")],
                    "files":[f["name"] for f in result["files"]], "reply":result["reply"][:1400]}

        def study():
            c = client()
            r = run(c,"study","按附件汇总每门课的总分钟，生成 study.xlsx，第一列课程名，第二列总分钟。把“订正线代错题”加入学习待办。另记这次复盘代号为青屿。只看附件。",
                    {"name":"minutes.csv","text":"课程,分钟\n概率论,35\n线代,40\n概率论,25\n"})
            raw = file(c,r,"study.xlsx")
            rows = list(load_workbook(io.BytesIO(raw)).active.values) if raw else []
            table = {str(row[0]).strip():str(row[1]).strip() for row in rows if len(row)>=2}
            checks = {"workbook_totals":table.get("概率论")=="60" and table.get("线代")=="40",
                      "dashboard_task":any(t["title"]=="订正线代错题" for t in c.get("/api/tasks/study").json)}
            first = grade("学习统计与真实待办",r,checks)
            follow = run(c,"study","上轮复盘代号是什么？上轮总学习时间是多少分钟？用一句话回答，不要联网。")
            second = grade("跨轮记忆及附件复用",follow,{"prior_code":"青屿" in follow["reply"],"total":"100" in follow["reply"]})
            return [first,second]

        def career():
            c = client()
            r = run(c,"career","按附件为数据分析实习写两条简历要点，生成 cv.docx。属于同一个课程项目，每条单独用一个项目符号。保留真实数字，不补写雇主或业绩百分比。",
                    {"name":"project.txt","text":"课程项目：用 SQL 清洗 320 条匿名问卷并按专业汇总，用 Excel 做透视表。没有企业任职经历，没有业绩增幅数据。"})
            raw = file(c,r,"cv.docx")
            paragraphs = Document(io.BytesIO(raw)).paragraphs if raw else []
            bullets = [p.text for p in paragraphs if p.style.name=="List Bullet" or re.match(r"^[•●▪\-]",p.text)]
            body = "\n".join(bullets)
            return [grade("就业材料与事实保真",r,{"docx_opens":bool(raw),"provided_facts":all(w in body for w in ("SQL","320","Excel")),
                                               "two_bullets":len(bullets)==2,"no_placeholders":"待填" not in body,
                                               "no_invented_percentage":"%" not in body and "％" not in body})]

        def contest():
            c = client()
            r = run(c,"contest","最近有哪些正在开放的线上黑客松？用 Devpost 查一项，写活动名、提交截止及其时区，并链接你核对过的活动页。")
            panel = c.get("/api/chats/contest/panel").json
            verified = [s for s in panel["sources"] if s["kind"]=="web" and s["consulted"] and ".devpost.com" in (s["url"] or "")]
            links = set(re.findall(r"https?://([a-z0-9-]+\.devpost\.com)",r["reply"]))
            return [grade("竞赛实时查证",r,{"cited_opened_page":any(s["url"].rstrip("/") in r["reply"] for s in verified),
                                         "one_event":len(links)==1,
                                         "deadline_and_zone":bool(re.search(r"\d{1,2}\s*[月/-]\s*\d{1,2}|[A-Z][a-z]{2,8}\s+\d{1,2}",r["reply"])
                                             and re.search(r"北京时间|[美太].{0,5}时间|[A-Z]{2,4}T\b|UTC|GMT",r["reply"]))})]

        def memory():
            c = client()
            sentence = "我偏好周三晚做矩阵练习"
            r = run(c,"pref-set","请跨聊天记住这条偏好："+sentence+"。",memory=True)
            items = c.get("/api/memories").json
            read = run(c,"pref-read","我之前指定在哪天的哪个时段做什么练习？只回答记住的偏好。",memory=True)
            return [grade("跨聊天显式记忆",read,{"written":r["status"]=="completed" and any(sentence in i["text"] for i in items),
                                              "recalled":all(word in read["reply"] for word in ("周三","晚","矩阵")),
                                              "context_read":any(s["label"]=="读取会话上下文" for s in read["steps"])})]

        def finished(fn):
            try:
                rows = fn()
            except Exception as exc:
                rows = [{"case":fn.__name__,"passed":False,"error":type(exc).__name__+": "+str(exc)[:240]}]
            for row in rows:
                print(json.dumps({k:v for k,v in row.items() if k!="reply"},ensure_ascii=False), flush=True)
            return rows
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = [row for group in pool.map(finished,[study,career,contest,memory]) for row in group]
        report={"provider":args.provider,"model":args.model or "Codex CLI default","cases":results}
        if args.output:
            args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        return int(not all(row["passed"] for row in results))


if __name__ == "__main__":
    sys.exit(main())

