import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urljoin

import monitor
import storage
from server import app


class OfficialEditionTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(storage, "DATA", Path(directory)))
        storage.setup()
        self.pages = {}
        self.enterContext(patch.object(monitor, "allowed", return_value=True))
        self.enterContext(patch.object(monitor, "request", side_effect=self.fetch))

    def fetch(self, url, home, extra=None):
        body = self.pages[url]
        return 200, ('<meta charset="utf-8">' + body).encode(), {}, url

    def poll(self, eid):
        monitor.poll(storage.BY_ID[eid]["url"], retry_timeout=False)
        return next(
            e
            for e in app.test_client().get("/api/state").json["events"]
            if e["id"] == eid
        )

    def test_latest_ministry_notice_outage_and_edition_transition(self):
        url = storage.BY_ID["c01"]["url"]
        title = "教育部关于举办中国国际大学生创新大赛（2026）的通知"
        old = title.replace("2026", "2025")
        self.pages[url] = (
            f'<dl id="list"><dd><a href="/old" title="{old}"></a></dd><dd><a href="/new" title="{title}"></a></dd></dl>'
        )
        news = urljoin(url, "/new")
        self.pages[news] = (
            f'<title>{title}</title><div id="downloadContent"><p>报名系统开放时间为2026年8月10日，报名截止时间为9月25日12时。</p></div>'
        )
        actual = self.poll("c01")["deadlines"]["registration"]
        self.assertEqual(
            (actual["instant"], actual["url"]), ("2026-09-25T12:00:00+08:00", news)
        )
        self.assertTrue(actual["confirmed"])
        self.pages[news] = self.pages[news].replace("25日12时", "27日15时30分")
        updated = self.poll("c01")["deadlines"]["registration"]
        self.assertEqual(updated["instant"], "2026-09-27T15:30:00+08:00")
        self.assertEqual(updated["previous"]["day"], actual["day"])
        with patch.object(monitor, "request", side_effect=monitor.requests.Timeout):
            stale = self.poll("c01")["deadlines"]["registration"]
        self.assertFalse(stale["confirmed"])
        self.assertEqual(stale["day"], updated["day"])
        self.pages[url] = self.pages[url].replace("2026", "2027")
        self.pages[news] = self.pages[news].replace("2026", "2027")
        self.assertIsNone(self.poll("c01")["deadlines"]["registration"]["previous"])
        self.pages[url] = self.pages[url].replace(
            "</dl>",
            '<dd><a href="/change" title="中国国际大学生创新大赛（2027）报名时间调整公告"></a></dd></dl>',
        )
        self.assertFalse(self.poll("c01")["deadlines"]["registration"]["confirmed"])

    def test_survey_group_deadlines_and_incomplete_edition(self):
        url = storage.BY_ID["c20"]["url"]
        edition = "第十七届全国大学生市场调查与分析大赛"
        title = f"关于{edition}的通知"
        self.pages[url] = (
            '<a href="/now">调查分析技能大赛</a><a href="/history">历届大赛</a>'
        )
        self.pages[urljoin(url, "/now")] = (
            f'<title>{edition}</title><h4>大赛通知<a href="/notices">更多</a></h4>'
        )
        index = urljoin(url, "/notices")
        self.pages[index] = (
            f'<li><a href="/rule" title="{title}"></a><span>2026/09/21</span></li><li><a href="/training" title="第十七届市调大赛指导教师报名培训"></a></li>'
        )
        rule = urljoin(url, "/rule")
        self.pages[rule] = (
            f'<title>{title}</title><div class="tjxqnr"><p>参赛报名：即日起至2026年10月31日。</p><p>研究生组&amp;在华留学生组，学生参赛报名截止日期可延到2026年11月15日。</p></div>'
        )
        e = self.poll("c20")
        self.assertIsNone(e["deadlines"]["registration"])
        college = e["deadlines"]["registration-college"]
        graduate = e["deadlines"]["registration-graduate"]
        self.assertEqual(
            (college["day"], graduate["day"]), ("2026-10-31", "2026-11-15")
        )
        self.assertTrue(college["confirmed"] and graduate["confirmed"])
        self.assertIn("研究生组", graduate["label"])
        self.assertEqual(graduate["url"], rule)
        self.pages[rule] = self.pages[rule].replace(
            "学生参赛报名截止日期可延到", "学生答辩时间为"
        )
        pending = self.poll("c20")["deadlines"]
        self.assertFalse(pending["registration-graduate"]["confirmed"])
        self.pages[urljoin(url, "/now")] = self.pages[urljoin(url, "/now")].replace(
            "十七", "十八"
        )
        self.assertIsNone(self.poll("c20")["deadlines"]["registration-graduate"])
