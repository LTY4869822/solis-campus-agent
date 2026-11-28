"""Real browser navigation, account handoff, project writes and mobile layout."""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import expect, sync_playwright
from test_competition_integration import CompetitionWorkspace
import solis_server


class BrowserIntegration(CompetitionWorkspace):
    def test_competition_workflow(self):
        url = f"http://127.0.0.1:{self.host(solis_server.app)}"
        native = f"http://127.0.0.1:{self.native_port}"
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge" if os.name=="nt" else None)
            context = browser.new_context(viewport={"width":1400,"height":900})
            page = context.new_page()
            errors = []
            page.on("pageerror",lambda err: errors.append(str(err)))
            page.goto(url)
            page.get_by_role("button",name="实习简历修改",exact=True).click()
            draft = page.get_by_role("textbox",name="消息")
            draft.fill("保留这段草稿")
            def click(label):
                page.get_by_role("button",name=label,exact=True).click()
            def metric(label):
                return page.locator(".tile").filter(has_text=label).locator(".number")
            click("空间")
            page.locator(".fullside [data-act=domain][data-id=contest]").click()
            expect(metric("参赛计划")).to_have_text("—")
            page.locator('.contest-deadline[data-id=c20]').first.click()
            frame = page.frame_locator("#competition-module iframe")
            dialog = frame.locator("#dialog")
            expect(dialog).to_contain_text("2026-10-31")
            expect(dialog).to_contain_text("2026-11-15")
            # Register at the native UI inside the workspace and continue the pending plan.
            frame.get_by_role("button",name="加入参赛计划").click()
            frame.locator('[data-action=register]').click()
            frame.locator('#auth-form [name=name]').fill("小周")
            frame.locator('#auth-form [name=password]').fill("browser-test-password")
            frame.locator('#auth-form button').click()
            expect(frame.locator("#identity")).to_contain_text("小周")
            expect(dialog.get_by_role("button",name="进入项目")).to_be_visible()
            dialog.get_by_role("button",name="收藏",exact=True).click()
            expect(dialog.get_by_role("button",name="取消收藏",exact=True)).to_be_visible()
            click("返回竞赛空间")
            expect(metric("参赛计划")).to_have_text("1")
            expect(metric("我的收藏")).to_have_text("1")
            state = context.request.get(native+"/api/state").json()
            self.assertIn("c20",state["state"]["projects"])
            self.assertIn("c20",state["state"]["saved"])
            click("竞赛日历")
            expect(frame.locator("#crumb-name")).to_have_text("竞赛日历")
            box = page.locator("#competition-module iframe").bounding_box()
            self.assertGreater(box["height"],700)
            click("首页")
            expect(draft).to_have_value("保留这段草稿")
            click("空间")
            expect(frame.locator("#crumb-name")).to_have_text("竞赛日历")
            click("返回竞赛空间")
            page.set_viewport_size({"width":390,"height":844})
            for label,crumb in [("组队大厅","组队大厅"),("项目推进","项目推进"),("我的项目","我的项目")]:
                click(label)
                expect(frame.locator("#crumb-name")).to_have_text(crumb)
                expect(frame.get_by_role("button",name="展开导航")).to_be_visible()
                box = page.locator("#competition-module iframe").bounding_box()
                self.assertLessEqual(box["x"]+box["width"],391)
                self.assertGreater(box["height"],650)
                click("返回竞赛空间")
            expect(metric("参赛计划")).to_have_text("1")
            page.route("**/api/competition",lambda route:route.fulfill(status=503,json={"error":"offline"}))
            page.evaluate("window.dispatchEvent(new Event('focus'))")
            expect(page.get_by_role("button",name="重新连接")).to_be_visible()
            page.unroute("**/api/competition")
            click("重新连接")
            expect(metric("参赛计划")).to_have_text("1")
            guest = browser.new_page()
            guest.goto(url+"/?view=contest")
            expect(guest.locator(".tile").filter(has_text="参赛计划").locator(".number")).to_have_text("—")
            page.goto(url+"/?view=me")
            page.get_by_role("textbox",name="昵称").fill("小周")
            click("保存资料")
            click("首页")
            page.get_by_role("button",name="展开侧栏").click()
            click("实习简历修改")
            expect(draft).to_have_value("保留这段草稿")
            payload=[]
            def capture(route):
                payload.append(route.request.post_data_json)
                route.fulfill(status=503,json={"error":"测试模式"})
            page.route("**/api/runs",capture)
            draft.fill("刚才看的比赛是哪场？")
            click("发送消息")
            expect(page.get_by_text("任务未启动。测试模式")).to_be_visible()
            self.assertEqual(payload[0]["context"]["profile"],{"name":"小周"})
            self.assertEqual(payload[0]["context"]["recentCompetitions"][-1]["id"],"c20")
            expect(draft).to_have_value("刚才看的比赛是哪场？")
            self.assertEqual(errors,[])
            browser.close()


if __name__ == "__main__":
    unittest.main()
