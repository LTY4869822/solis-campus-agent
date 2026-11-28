"""Exercise the public interface in isolated browser sessions and a fresh database."""

import sys
import tempfile
import threading
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import WSGIRequestHandler, make_server

import storage
import monitor
from server import app


class Quiet(WSGIRequestHandler):
    def log(self, *args):
        pass


def action(page, name):
    return page.locator(f'[data-action="{name}"]').first


def register(page, url, name, from_event=False):
    page.goto(url, wait_until="domcontentloaded")
    page.locator(".news-strip").wait_for(timeout=45000)
    if from_event:
        page.locator("[data-action=detail][data-id=ugnas]").first.click()
        action(page, "participate").click()
    else:
        page.locator("#identity").click()
    action(page, "register").click()
    page.locator("#auth-form [name=name]").fill(name)
    page.locator("#auth-form [name=password]").fill("integration-password")
    page.locator("#auth-form button").click()
    expect(page.locator("#identity")).to_contain_text(name, timeout=60000)


def official_check(day, offline=False):
    source = storage.BY_ID["ugnas"]["url"]
    start = (day - timedelta(days=12)).isoformat()
    html = (
        "<html><title>绿联 AI NAS 黑客松</title><body>"
        + "参赛须知 " * 15
        + f"报名与开发期 {start} 至 {day.isoformat()}。参赛安排详见本届赛事公告。</body></html>"
    ).encode()
    with (
        patch.object(monitor, "allowed", return_value=True),
        patch.object(
            monitor,
            "request",
            return_value=(200, html, {}, source),
            side_effect=monitor.requests.Timeout() if offline else None,
        ),
    ):
        monitor.poll(source, retry_timeout=False)


def visit(page, name):
    page.locator(f'#nav a[href="#{name}"]').click()


def submit(page, form):
    page.locator(form + " button").last.click()
    expect(page.locator("dialog")).not_to_be_visible()


def main():
    expect.set_options(timeout=20000)
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
        storage.DATA = Path(folder)
        storage.setup()
        server = make_server("127.0.0.1", 0, app, threaded=True, request_handler=Quiet)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            browser = pw.chromium.launch(
                channel="chrome", args=["--disable-gpu"], timeout=180000
            )
        except Exception:
            browser = pw.chromium.launch()
        errors = []
        alice, bob = [
            browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
            for _ in range(2)
        ]
        for page in (alice, bob):
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.set_default_timeout(20000)
            page.set_default_navigation_timeout(90000)
        url = f"http://127.0.0.1:{server.server_port}/"
        try:
            first_day = datetime.now(monitor.CN).date()
            official_check(first_day)
            register(alice, url, "林晓", from_event=True)
            expect(alice.locator("dialog [data-action=project]")).to_be_visible()
            alice.get_by_role("button", name="在日历中查看").click()
            expect(alice.locator(".day-notes .registration")).to_have_count(1)
            # Repeat the original request as a browser retry, then start a fresh page.
            assert alice.request.post(
                url + "api/command", data={"op": "participate", "event": "ugnas"}
            ).ok
            alice.reload()
            expect(alice.locator(".day-notes .registration")).to_have_count(1)
            visit(alice, "overview")
            register(bob, url, "周宁")
            expect(alice.locator(".card")).to_have_count(12)
            action(alice, "more").click()
            expect(alice.locator(".card")).to_have_count(24)
            action(alice, "monitor").click()
            action(alice, "monitor-issues").click()
            expect(alice.locator(".source-line").first).to_be_visible()
            action(alice, "close").click()
            alice.locator("[data-action=detail][data-id=ugnas]").first.click()
            expect(alice.locator("dialog [data-action=project]")).to_be_visible()
            action(alice, "close").click()
            visit(alice, "studio")
            expect(alice.locator(".artifact-panel")).to_be_visible()
            expect(alice.locator(".chat-panel,.tab-chat")).to_have_count(0)
            alice.get_by_role("button", name="切换参赛项目").click()
            alice.get_by_role("textbox", name="搜索参赛项目").fill("NAS")
            expect(alice.locator("#project-results .picker-row")).to_have_count(1)
            alice.locator("#project-query").press("Enter")
            visit(alice, "calendar")
            action(alice, "new-plan").click()
            alice.locator("#plan-form [name=label]").fill("路演排练")
            submit(alice, "#plan-form")
            expect(alice.locator(".day-notes")).to_contain_text("路演排练")
            official_check(first_day, offline=True)
            expect(alice.locator(".day-notes")).to_contain_text("报名截止 · 待复核")
            alice.locator(".day-notes .registration button").click()
            expect(alice.locator("dialog")).to_contain_text("上次官方日期 · 待复核")
            expect(alice.get_by_role("link", name="查看官方依据")).to_have_attribute(
                "href", storage.BY_ID["ugnas"]["url"]
            )
            action(alice, "close").click()
            extended = first_day + timedelta(days=2)
            official_check(extended)
            expect(alice.locator(".day-notes .registration")).to_have_count(0)
            expect(alice.locator(".day-notes")).to_contain_text("路演排练")
            alice.locator(".upcoming .registration button").click()
            expect(alice.locator("dialog")).to_contain_text(
                f"原 {first_day} → 现 {extended}"
            )
            expect(alice.get_by_role("link", name="上次依据")).to_have_attribute(
                "href", storage.BY_ID["ugnas"]["url"]
            )
            action(alice, "close").click()
            visit(alice, "teams")
            action(alice, "new-team").click()
            for name, value in (
                ("event", "ugnas"),
                ("title", "山脊小队"),
                ("role", "设计师"),
                ("when", "周末"),
                ("note", "共同开发参赛原型"),
            ):
                field = alice.locator(f"#team-form [name={name}]")
                if name == "event":
                    field.select_option(value)
                else:
                    field.fill(value)
            submit(alice, "#team-form")
            visit(bob, "teams")
            action(bob, "seek").click()
            bob.locator("#seek-form [name=event]").select_option("ugnas")
            bob.locator("#seek-form [name=role]").fill("设计师")
            bob.locator("#seek-form [name=note]").fill("周末做模型")
            submit(bob, "#seek-form")
            action(alice, "invite").click()
            expect(bob.locator(".request-strip").first).to_contain_text("邀请你加入")
            bob.locator(".request-strip").first.locator('[data-action="join"]').click()
            action(bob, "confirm-join").click()
            expect(bob.locator(".recruit-foot")).to_contain_text("进入团队项目")
            for page in (alice, bob):
                visit(page, "studio")
                expect(page.locator("#send-chat")).to_be_visible()
            bob.locator("#agent-prompt").fill("给 Agent 的草稿")
            removed = '[data-agent="summary"], [data-agent="delivery"], [data-agent="plan"], [data-agent="archive"]'
            expect(alice.locator(removed)).to_have_count(0)
            alice.locator("#agent-prompt").fill("交付检查")
            alice.locator("#agent-prompt").press("Enter")
            expect(bob.locator(".agent-proposals")).to_be_visible()
            expect(bob.locator(".agent-text").last).to_contain_text(
                "还没有可识别的章程"
            )
            expect(alice.locator("#agent-prompt")).to_have_value("")
            expect(bob.locator(removed)).to_have_count(0)
            expect(bob.locator(".agent-feed .agent-trace")).to_have_count(0)
            alice.get_by_role("button", name="运行历史").click()
            expect(alice.locator("dialog .agent-trace")).to_be_visible()
            expect(alice.locator("dialog").locator(removed)).to_have_count(0)
            alice.keyboard.press("Escape")
            expect(bob.locator("#agent-prompt")).to_have_value("给 Agent 的草稿")
            bob.locator('[data-agent="dismiss"]').click()
            expect(alice.locator(".agent-signed")).to_contain_text("已略过")
            bob.locator("#send-chat input[name=text]").fill("尚未发送的草稿")
            alice.locator("#send-chat input[name=text]").fill("请看最新模型")
            alice.locator("#send-chat button").click()
            expect(bob.locator(".chat-list")).to_contain_text("请看最新模型")
            expect(bob.locator("#send-chat input[name=text]")).to_have_value(
                "尚未发送的草稿"
            )
            bob.locator("#send-chat button").click()
            expect(alice.locator(".chat-list")).to_contain_text("尚未发送的草稿")
            bob.set_viewport_size({"width": 390, "height": 844})
            expect(bob.locator("#send-chat")).not_to_be_visible()
            bob.get_by_role("button", name="队聊", exact=True).click()
            bob.locator("input[data-upload=chat]").set_input_files(
                {
                    "name": "讨论笔记.md",
                    "mimeType": "text/markdown",
                    "buffer": b"team notes",
                }
            )
            expect(alice.locator(".chat-list")).to_contain_text("讨论笔记.md")
            shared_file = alice.locator(".chat-list [data-work-file]").first
            shared_file.drag_to(alice.locator(".artifact-panel"))
            artifact = alice.locator(".artifact-row").first
            expect(artifact).to_contain_text("讨论笔记.md")
            artifact.drag_to(alice.locator("#agent-compose"))
            expect(alice.locator("#agent-file")).to_have_value(
                shared_file.get_attribute("data-work-file")
            )
            artifact.click()
            expect(alice.frame_locator(".file-frame").locator("pre")).to_have_text(
                "team notes"
            )
            alice.get_by_role("button", name="放大预览").click()
            expect(alice.locator("dialog.file-expanded")).to_be_visible()
            alice.get_by_role("button", name="仓库中定位").click()
            expect(alice.locator(".shelf-row").first).to_be_focused()
            alice.get_by_role("button", name="Agent 对话", exact=True).click()
            alice.get_by_role("button", name="新建聊天").click()
            expect(alice.locator(".thread-current")).to_contain_text("新对话")
            expect(alice.locator(".agent-turn")).to_have_count(0)
            alice.locator(".thread-current").click()
            alice.locator('dialog [data-space="select-thread"][data-id="0"]').click()
            expect(alice.locator(".agent-signed")).to_contain_text("已略过")
            bob.get_by_role("button", name="Agent 对话", exact=True).click()
            expect(bob.locator("#agent-prompt")).to_have_value("给 Agent 的草稿")
            bob.set_viewport_size({"width": 1440, "height": 900})
            expect(bob.locator("#send-chat")).to_be_visible()
            for page in (alice, bob):
                page.locator('[data-action="studio-mode"][data-id="tasks"]').click()
            alice.locator("#add-task input").fill("完善展示材料")
            alice.locator("#add-task button").click()
            bob.locator(".resource-head h2").click()
            expect(bob.locator(".kanban")).to_contain_text("完善展示材料")
            bob.locator('[data-task="1"]').check()
            alice.locator(".resource-head h2").click()
            expect(alice.locator(".lane.done")).to_contain_text("完善展示材料")
            for page in (alice, bob):
                page.locator("[data-action=studio-mode][data-id=files]").click()
            for i, uploader in enumerate((alice, bob), 1):
                uploader.locator("input[data-upload=file]").set_input_files(
                    {
                        "name": "brief.txt",
                        "mimeType": "text/plain",
                        "buffer": f"iteration {i}".encode(),
                    }
                )
                expect(bob.locator(".shelf-row")).to_have_count(i + 1)
                if i == 1:
                    bob.locator(".shelf-row").last.drag_to(bob.locator(".chat-panel"))
                    expect(alice.locator(".chat-list .message").last).to_contain_text(
                        "v1"
                    )
            expect(alice.locator(".shelf-row").last).to_contain_text("v2 · 周宁")
            outside = browser.new_context()
            outside.request.post(
                url + "api/auth/register",
                data={"name": "队外试用者", "password": "integration-password"},
            )
            fid = bob.locator(".shelf-row").last.get_attribute("data-file-row")
            for target in (
                "api/files/" + fid,
                "api/files/" + fid + "/view",
                "api/final/ugnas",
            ):
                assert outside.request.get(url + target).status == 404
            outside.close()
            bob.locator(".shelf-row").last.get_by_role("button").click()
            expect(alice.locator(".final-label")).to_be_visible()
            alice.get_by_role("button", name="添加来源").click()
            alice.locator(".source-form [name=url]").fill(
                "https://example.org/fieldwork"
            )
            alice.locator(".source-form [name=title]").fill("参赛资料清单")
            alice.locator(".source-form [name=note]").fill("周五核对交付物")
            alice.get_by_role("button", name="保存来源").click()
            expect(alice.locator(".all-source-list")).to_contain_text("周五核对交付物")
            expect(bob.locator(".source-shortlist")).to_contain_text(
                "example.org/fieldwork"
            )
            alice.keyboard.press("Escape")
            alice.locator(".changes-entry").click()
            expect(alice.locator(".patch-add")).to_have_text("+iteration 2")
            expect(alice.locator(".patch-remove")).to_have_text("-iteration 1")
            alice.locator(".version-link").first.click()
            expect(alice.frame_locator(".file-frame").locator("pre")).to_have_text(
                "iteration 1"
            )
            alice.keyboard.press("Escape")
            with alice.expect_download() as export:
                alice.locator('a[href^="/api/final/"]').click()
            assert export.value.suggested_filename.endswith(".zip")
            old_rules = "第一条 须提交《旧摘要.pdf》。"
            new_rules = "第二条 参赛队须提交《brief.txt》和《演示视频.mp4》。"
            for version, rules in enumerate((old_rules, new_rules), 1):
                alice.locator("input[data-upload=file]").set_input_files(
                    {
                        "name": "参赛章程.md",
                        "mimeType": "text/markdown",
                        "buffer": rules.encode(),
                    }
                )
                expect(bob.locator(".shelf-row").last).to_contain_text(f"v{version}")
            bob.locator("[data-action=studio-mode][data-id=agent]").click()
            bob.locator("#agent-prompt").fill("交付还缺什么？")
            bob.locator("#agent-prompt").press("Enter")
            answer = bob.locator(".agent-text").last
            expect(answer).to_contain_text("依据《参赛章程.md》 v2")
            expect(answer).to_contain_text(new_rules)
            expect(answer).to_contain_text("已选为最终版")
            expect(answer).to_contain_text("尚未找到同名文件《演示视频.mp4》")
            expect(answer).not_to_contain_text("旧摘要")
            with bob.expect_popup() as popup:
                bob.locator(".agent-citation").last.click()
            expect(popup.value.locator("pre")).to_have_text(new_rules)
            popup.value.close()
            visit(alice, "archive")
            action(alice, "edit-work").click()
            alice.locator("#work-form [name=title]").fill("林间 NAS")
            alice.locator("#work-form [name=contribution]").fill("实现文件检索")
            submit(alice, "#work-form")
            expect(alice.locator(".folio-copy")).to_contain_text("林间 NAS")
            action(alice, "award").click()
            alice.locator("#award-form [name=title]").fill("创意奖")
            alice.locator("#award-form [name=proof]").set_input_files(
                {
                    "name": "proof.pdf",
                    "mimeType": "application/pdf",
                    "buffer": b"%PDF-1.4 local test",
                }
            )
            submit(alice, "#award-form")
            alice.locator("[data-action=archive-mode][data-id=awards]").click()
            expect(alice.locator(".award-record")).to_contain_text("创意奖")
            alice.reload()
            expect(alice.locator(".folio-copy")).to_contain_text("林间 NAS")
            for width in (360, 390, 768, 1024, 1440):
                alice.set_viewport_size({"width": width, "height": 900})
                for section in ("overview", "calendar", "teams", "studio", "archive"):
                    alice.goto(url + "#" + section)
                    expect(alice.get_by_role("heading", level=1)).to_be_visible()
                    actual = alice.evaluate("document.documentElement.scrollWidth")
                    assert actual <= width + 1, (section, width, actual)
            assert not errors, errors
            print(
                "PASS: two-account UI, calendar, teams, live chat with focused draft, task sync, file versions, ZIP, award proof, persistence, 25 responsive views."
            )
        finally:
            browser.close()
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
