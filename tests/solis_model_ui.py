"""Browser acceptance checks for model settings, navigation and conversation drafts."""
import re
import os
from pathlib import Path
import sys
import tempfile
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import WSGIRequestHandler, make_server


class Quiet(WSGIRequestHandler):
    def log(self, *args):
        pass


def verify_sidebar(page):
    folder = page.get_by_role("button", name="数学建模备赛", exact=True)
    project = page.get_by_role("group", name="数学建模备赛的聊天")
    prompt = page.get_by_role("textbox", name="消息")
    pinned = page.get_by_role("button", name="实习简历修改", exact=True)
    global_chat = page.get_by_role("button", name="本周学习时间安排", exact=True)
    new_chat = page.get_by_role("button", name="新聊天", exact=True)
    pane = page.locator(".inspector")

    pinned.click()
    expect(pane).to_have_count(0)
    prompt.fill("简历草稿")
    page.locator("#file").set_input_files({"name":"note.txt","mimeType":"text/plain","buffer":b"resume facts"})
    expect(page.locator(".attachment")).to_contain_text("note.txt")
    page.get_by_role("button",name="实习简历修改清单",exact=True).click()
    expect(pane.locator(".dock-paper")).to_be_visible()
    folder.click()
    expect(folder).to_have_attribute("aria-expanded","true")
    expect(page.get_by_text("最近聊天",exact=True)).to_be_visible()
    expect(global_chat).to_be_visible()
    expect(pinned).to_be_visible()
    expect(prompt).to_have_value("简历草稿")
    expect(pane.locator(".dock-paper")).to_be_visible()
    folder.press("Enter")
    expect(folder).to_have_attribute("aria-expanded","false")
    expect(prompt).to_have_value("简历草稿")
    folder.click()
    project.get_by_role("button",name="建模竞赛的队伍分工",exact=True).click()
    expect(prompt).to_have_attribute("placeholder","继续「建模竞赛的队伍分工」的对话…")
    expect(prompt).to_have_value("")
    expect(pane).to_have_count(0)
    expect(page.locator(".attachment")).to_have_count(0)
    pinned.click()
    expect(prompt).to_have_value("简历草稿")
    expect(page.locator(".attachment")).to_contain_text("note.txt")
    expect(pane.locator(".dock-paper")).to_be_visible()
    page.get_by_role("button",name="展开或收起产物区").click()
    pinned.click()
    expect(pane).to_have_count(0)

    project.get_by_role("button",name="在数学建模备赛中新建聊天").click()
    expect(prompt).to_have_attribute("placeholder","在「数学建模备赛」中开始新聊天…")
    prompt.fill("项目草稿")
    new_chat.click()
    expect(prompt).to_have_value("")
    expect(prompt).to_have_attribute("placeholder","给序光发消息…")
    prompt.fill("普通草稿")
    page.get_by_role("button",name="新建项目",exact=True).click()
    page.get_by_role("textbox",name="项目名称").fill("课程练习")
    page.get_by_role("button",name="创建项目").click()
    expect(prompt).to_have_value("普通草稿")
    expect(page.get_by_role("group",name="课程练习的聊天")).to_be_visible()
    project.get_by_role("button",name="在数学建模备赛中新建聊天").click()
    expect(prompt).to_have_value("项目草稿")

    payloads = []
    def accept_run(route):
        body = route.request.post_data_json
        payloads.append(body)
        route.fulfill(status=202,json={"id":body["id"]})
    page.route("**/api/runs",accept_run)
    page.route("**/api/runs/*",lambda route: route.fulfill(json={
        "status":"completed","reply":"测试任务返回","steps":[],"events":[],"files":[]}))
    page.get_by_role("button",name="发送消息").click()
    expect(page.get_by_text("测试任务返回")).to_be_visible()
    expect(project.get_by_role("button",name="项目草稿",exact=True)).to_be_visible()
    assert payloads[-1]["context"]["project"]=="数学建模备赛"
    new_chat.click()
    expect(prompt).to_have_value("普通草稿")
    page.get_by_role("button",name="发送消息").click()
    expect(page.get_by_text("测试任务返回")).to_be_visible()
    assert payloads[-1]["context"]["project"]==""
    expect(project.get_by_role("button",name="普通草稿",exact=True)).to_have_count(0)
    new_chat.click()
    expect(prompt).to_have_value("")

    project.get_by_role("button",name="置顶 项目草稿").click()
    expect(project.get_by_role("button",name="取消置顶 项目草稿")).to_have_count(1)
    expect(page.locator('.fullside > .chatline [data-act=pin][aria-label="取消置顶 项目草稿"]')).to_have_count(1)
    expect(global_chat).to_be_visible()
    page.get_by_role("button",name="空间",exact=True).click()
    page.get_by_role("button",name="首页",exact=True).click()
    expect(folder).to_have_attribute("aria-expanded","true")

    # On a narrow screen the drawer stays open for folder disclosure, then closes on chat selection.
    page.set_viewport_size({"width":390,"height":844})
    page.get_by_role("button",name="展开侧栏",exact=True).click()
    folder.click()
    expect(page.locator("#frame")).to_have_class(re.compile("mobile-open"))
    global_chat.click()
    expect(page.locator("#frame")).not_to_have_class(re.compile("mobile-open"))
    expect(page.get_by_text("我周末想集中复习概率论。",exact=True)).to_be_visible()


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    with tempfile.TemporaryDirectory(prefix="solis-ui-eval-") as tmp:
        os.environ["SOLIS_DATA"] = tmp
        import solis_server
        solis_server.setup()
        server = make_server("127.0.0.1",0,solis_server.app, request_handler=Quiet)
        Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="msedge" if os.name=="nt" else None)
                page = browser.new_page()
                errors = []
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.goto("http://127.0.0.1:"+str(server.server_port))
                page.get_by_role("button", name="标准模式").click()
                page.get_by_role("button", name="配置模型接口").click()
                page.get_by_role("combobox", name="执行器", exact=True).select_option("compatible")
                page.get_by_label("接口地址").fill("http://127.0.0.1:11434/v1")
                page.get_by_label("模型 ID").fill("eval-local")
                page.get_by_role("button", name="保存设置").click()
                page.get_by_text("已保存模型设置", exact=True).wait_for()
                page.get_by_role("button", name="首页").click()
                page.get_by_text("Pydantic AI · eval-local",exact=True).wait_for()
                page.reload()
                page.get_by_text("Pydantic AI · eval-local",exact=True).wait_for()
                verify_sidebar(page)
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
    print("PASS: model settings, project disclosure, global lists, scoped drafts, sends, artifacts and mobile navigation")


if __name__ == "__main__":
    main()

