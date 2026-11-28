"""Poll the configured public sources, keep last-good evidence and diff notices."""

import hashlib
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from io import BytesIO
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

import requests
from bs4 import BeautifulSoup

from storage import CATALOG, connection, dump, now, setup
from competition_feeds import run_bulletins, run_feeds
from event_dates import record_deadlines
import official_editions

AGENT = "FieldworkCalendar/1.0"
INTERVAL = max(60, int(os.environ.get("FIELDWORK_POLL_SECONDS", "300")))
KEYWORDS = re.compile(
    r"通知|公告|报名|延期|调整|获奖|公示|提交|截止|赛程|赛题|章程|赛规|获奖|公布|registration|deadline|schedule|announcement",
    re.I,
)
BAD = re.compile(
    r"验证码|access denied|网站出售|domain for sale|博彩|在线赌场|网站防火墙|just a moment",
    re.I,
)
DATE = r"(20\d{2})[年./-](\d{1,2})[月./-](\d{1,2})"
CN = timezone(timedelta(hours=8))
robots_cache = {}
browser_slots = threading.BoundedSemaphore(2)
PARSER_VERSION = 4
# These organisers also publish unrelated competitions or general association news.
EVENT_SCOPES = {
    "c01": r"中国国际大学生创新大赛",
    "c02": r"课外学术科技作品|大挑",
    "c03": r"创业计划(?:竞|大)赛|小挑",
    "c14": r"物流设计大赛",
    "c35": r"周培源|大学生力学竞赛",
    "c37": r"中国机器人大赛|RoboCup.*中国赛",
    "c40": r"睿抗.*(?:大赛|竞赛)|RAICOM",
    "c47": r"商业精英挑战赛",
    "c50": r"好创意|数字艺术设计大赛",
    "c57": r"跨文化能力大赛",
    "c60": r"水利创新设计",
    "c67": r"测绘学科创新创业|测绘.*智能大赛",
    "c73": r"企业(?:竞争|经营)?模拟(?:大|竞)赛",
    "c74": r"数智化企业经营|企业经营沙盘",
    "c75": r"数字建筑创新应用大赛",
    "c82": r"选拔赛|(?:中国|国家)集训队|中国代表团",
    "c83": r"金砖国家技能发展与技术创新大赛|金砖大赛",
}

EDITION_READERS = {
    "www.moe.gov.cn": official_editions.innovation,
    "www.china-cssc.org": official_editions.survey,
}


def matches_official(eid, title):
    pattern = EVENT_SCOPES.get(eid)
    return not pattern or bool(re.search(pattern, title, re.I))


# Each public portal uses its own domain to select the organiser's tenant.
MOOC_PORTALS = {
    "umic.moocollege.com": ("全国大学生机械创新设计大赛", "202"),
    "www.huacanjiang.com": ("华灿奖", "3"),
    "gd.moocollege.com": ("全国大学生光电设计竞赛", "3"),
    "www.gczbds.org": ("过程装备实践与创新大赛", "3"),
    "wlsycx.moocollege.com": ("全国大学生物理实验竞赛", "3"),
    "www.robotcontest.cn": ("中国高校智能机器人创意大赛", "3"),
    "www.jcyxds.com": ("全国大学生医学创新大赛", "3"),
    "ssfkds.moocollege.com": ("全国本科院校税收风险管控案例大赛", "3"),
}
# Public frontend dependencies observed on the organisers' notice pages.
BROWSER_ASSETS = {
    "dasai.lanqiao.cn": {
        "assets.lanqiao.cn",
        "www.lanqiao.cn",
        "www.guoxinlanqiao.com",
    },
    "www.structurecontest.com": {"web.moocollege.com"},
    "www.robocom.com.cn": {"service.robocom.com.cn"},
    "www.jxds.tech": {"server.jxds.tech"},
}


def rendered_page(url):
    """Read JS-rendered public pages in a fresh, credential-free browser."""
    from playwright.sync_api import sync_playwright

    with browser_slots, sync_playwright() as pw:
        channel = os.environ.get("FIELDWORK_BROWSER")
        try:
            browser = pw.chromium.launch(channel=channel or "chrome", headless=True)
        except Exception:
            if channel:
                raise
            browser = pw.chromium.launch(headless=True)
        try:
            ctx = browser.new_context(
                user_agent=AGENT, accept_downloads=False, service_workers="block"
            )
            page = ctx.new_page()

            def restrict(route):
                req = route.request
                # Pages can use their own data endpoints; ignore heavy media, trackers and popups.
                if (
                    (
                        req.method != "GET"
                        and not (
                            req.method == "POST"
                            and urlsplit(url).hostname == "cid.nju.edu.cn"
                            and req.url
                            == "https://cid.nju.edu.cn/chemistrystudy/backstage/news/shownewsoutside"
                        )
                    )
                    or req.resource_type in ("media", "image", "font")
                    or not (
                        same_site(url, req.url)
                        or urlsplit(req.url).scheme == "https"
                        and urlsplit(req.url).hostname
                        in BROWSER_ASSETS.get(urlsplit(url).hostname, set())
                        and req.resource_type
                        in ("script", "stylesheet", "xhr", "fetch")
                    )
                ):
                    route.abort()
                else:
                    route.continue_()

            ctx.route("**/*", restrict)
            response = page.goto(url, wait_until="domcontentloaded", timeout=18000)
            if response and response.status >= 400:
                raise ValueError(f"HTTP {response.status}")
            try:
                page.wait_for_function(
                    "document.body && document.body.innerText.trim().length > 100",
                    timeout=5500,
                )
            except Exception:
                pass
            try:
                page.wait_for_load_state("networkidle", timeout=3000)
            except Exception:
                pass
            return page.content()
        finally:
            browser.close()


def pdf_windows(buf, url):
    from pypdf import PdfReader

    plain = re.sub(
        r"\s+",
        "",
        "".join(p.extract_text() or "" for p in PdfReader(BytesIO(buf)).pages[:20]),
    )
    tracks = {}
    for event in CATALOG:
        if event["url"] != url or not event.get("track"):
            continue
        period = DATE + r"日?(\d{1,2}:\d{2})"
        found = re.search(
            re.escape(event["track"])
            + r"[^。]{0,35}?报名(?:及提交作品)?时间[：:]"
            + period
            + r"[—–至~-]+"
            + period,
            plain,
        )
        if not found:
            continue
        y, m, d, t, y2, m2, d2, t2 = found.groups()
        a, b = date_value(y, m, d), date_value(y2, m2, d2)
        if not a or not b or b < a:
            continue
        tracks[event["id"]] = {
            "scope": event["name"],
            "open": a,
            "end": b,
            "startTime": a + "T" + t.zfill(5) + ":00+08:00",
            "endTime": b + "T" + t2.zfill(5) + ":00+08:00",
            "evidence": found.group(0),
            "url": url,
            "delivery": b if "及提交作品时间" in found.group(0) else "",
        }
    if not tracks:
        raise ValueError("官方附件时间字段待核实")
    return plain, tracks


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def clean(text):
    return " ".join(text.split()).strip()


def date_value(year, month, day):
    try:
        return datetime(int(year), int(month), int(day)).date().isoformat()
    except ValueError:
        return ""


def same_site(a, b):
    x, y = urlsplit(a), urlsplit(b)
    return (
        y.scheme in ("http", "https")
        and not y.username
        and not y.password
        and y.port in (None, 80, 443)
        and (x.hostname or "").removeprefix("www.")
        == (y.hostname or "").removeprefix("www.")
    )


def request(url, home, extra=None):
    for _ in range(5):
        if not same_site(home, url):
            raise ValueError("跨站跳转待核实")
        with requests.get(
            url,
            headers={"User-Agent": AGENT, **(extra or {})},
            timeout=(4, 8),
            stream=True,
            allow_redirects=False,
        ) as r:
            if r.is_redirect:
                url = urljoin(url, r.headers["Location"])
                continue
            payload = bytearray()
            for piece in r.iter_content(65536):
                payload.extend(piece)
                if len(payload) > 2500000:
                    raise ValueError("页面超过采集上限")
            return r.status_code, bytes(payload), dict(r.headers), url
    raise ValueError("跳转次数过多")


def allowed(url):
    parts = urlsplit(url)
    origin = urlunsplit((parts.scheme, parts.netloc, "", "", ""))
    cached = robots_cache.get(origin)
    if not cached or time.monotonic() - cached[0] > 3600:
        status, buf, _, _ = request(origin + "/robots.txt", origin)
        if status >= 500 or status == 429:
            raise ValueError("站点稍后重试")
        robot = RobotFileParser()
        robot.parse(
            ["User-agent: *", "Disallow: /"]
            if status in (401, 403)
            else buf.decode("utf-8", "replace").splitlines()
            if status == 200
            else []
        )
        cached = robots_cache[origin] = (time.monotonic(), robot)
    return cached[1].can_fetch(AGENT, url)


def kind(title):
    for label, pattern in [
        ("改期", "延期|延长|推迟|调整|变更"),
        ("报名", "报名|registration"),
        ("提交", "提交|截止|deadline"),
        ("结果", "获奖|名单|公示|结果"),
    ]:
        if re.search(pattern, title, re.I):
            return label
    return "公告"


def parse_page(html, base):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "footer"]):
        tag.decompose()
    title = clean(soup.title.get_text() if soup.title else "")
    plain = clean(soup.get_text(" ", strip=True))
    if BAD.search(title) or len(plain) < 65:
        raise ValueError("页面需专用适配")
    notices = {}
    for a in soup.select("a[href]"):
        text = clean(a.get("title") or a.get_text(" ", strip=True))
        link = urljoin(base, a["href"])
        if not urlsplit(link).fragment.startswith("/"):
            link = link.split("#")[0]
        article_path = re.search(
            r"/(?:article/\d+|news/[^/]+|info/\d+/\d+|c/20\d\d-|contents/\d+/\d+|a/\d+-\d+\.html)|article_info\.php\?id=",
            link,
            re.I,
        )
        if (
            not 9 <= len(text) <= 200
            or not (KEYWORDS.search(text) or article_path and len(text) >= 14)
            or not same_site(base, link)
            or link == base
            or link in notices
        ):
            continue
        # Publication dates come only from this item, never from a neighbouring item.
        found = re.search(DATE, text)
        if not found:
            parent = a.find_parent("li") or a.find_parent("tr")
            if parent and len(parent.select("a[href]")) <= 2:
                found = re.search(DATE, clean(parent.get_text(" ", strip=True)))
        published = date_value(*found.groups()) if found else ""
        if not published:
            reverse = re.search(
                r"(\d{2})-(\d{2})\.(20\d{2})", a.get_text(" ", strip=True)
            )
            if reverse:
                published = date_value(reverse[3], reverse[1], reverse[2])
        notices[link] = {"title": notice_title(text), "published": published}
    # Some competition platforms render notice cards without an href. Keep the
    # real listing URL and use the headline only as its internal change key.
    linked_titles = {item["title"] for item in notices.values()}
    for node in soup.find_all(
        ["li", "div", "span", "p", "h2", "h3", "h4", "h5", "strong"]
    ):
        if node.find_parent("a") or node.find(recursive=False):
            continue
        headline = clean(node.get_text(" ", strip=True))
        if (
            not 12 <= len(headline) <= 118
            or headline in linked_titles
            or not re.search(
                r"(?:通知|公告|公示|报名指南|获奖名单|参赛指南|竞赛规程|比赛规则)$",
                headline,
            )
        ):
            continue
        if not re.search(r"赛|届|组委会", headline):
            continue
        adjacent = clean(node.parent.get_text(" ", strip=True))
        stamp = (
            re.search(DATE, adjacent) if len(adjacent) < len(headline) + 32 else None
        )
        key = "headline:" + digest(headline)
        notices[key] = {
            "title": headline,
            "published": date_value(*stamp.groups()) if stamp else "",
            "url": base,
        }
    return title, plain, dict(list(notices.items())[:24])


VIEW_COUNT = re.compile(
    r"\d+\s*(?:条|次)?(?:阅读量|浏览量)|(?:阅读量|浏览量|点击量|浏览次数|点击次数)[：:\s]*\d+(?:次)?"
)


def notice_title(text):
    text = clean(VIEW_COUNT.sub("", text))
    # Several official lists append their viewer count and publication timestamp.
    return re.sub(
        r"\s+20\d\d[-/.]\d{1,2}[-/.]\d{1,2}\s+\d{1,2}:\d{2}(?::\d{2})?$", "", text
    )


def edition_dates(url, plain):
    # This landing page describes one edition, so its labelled window is unambiguous.
    host = urlsplit(url).hostname
    if host == "www.matiji.net" and urlsplit(url).path == "/matibei":
        rounds = re.search(
            r"职业院校赛道\s*[&＆]\s*青少年挑战赛道入门组[：:]\s*初赛[（(]省赛[）)]第一场\s*("
            + DATE
            + r"日)\s*初赛[（(]省赛[）)]第二场\s*("
            + DATE
            + r"日)",
            plain,
        )
        if rounds:
            return {
                "stages": [
                    "职业院校赛道省赛第一场 · " + rounds[1],
                    "职业院校赛道省赛第二场 · " + rounds[5],
                ],
                "url": url,
            }
    if host == "hackmit.org":
        stage = re.search(
            r"HackMIT (20\d{2})\s+(Mid-September).*?Notify me", plain, re.I
        )
        if stage:
            return {
                "stages": [
                    "HackMIT " + stage[1] + " · " + stage[2] + "（官网已开放消息提醒）"
                ],
                "url": url,
            }
    if host in ("www.3chuang.net", "3chuang.net"):
        match = re.search(
            r"团队注册报名时间为\s*" + DATE + r"日?\s*[—–至~-]+\s*" + DATE + r"日?",
            plain,
        )
        if match:
            a, b = date_value(*match.groups()[:3]), date_value(*match.groups()[3:])
            if a and b and a <= b:
                edition = re.search(
                    r"第[一二三四五六七八九十百\d]+届.{0,45}?(?:三创赛|挑战赛)",
                    plain[max(0, match.start() - 180) : match.start()],
                )
                return {
                    "open": a,
                    "end": b,
                    "url": url,
                    "evidence": match[0],
                    "scope": edition[0] if edition else "本届三创赛 · 团队注册报名",
                }
    if host == "hackthenorth.com":
        match = re.search(
            r"Hacker and Volunteer applications are closed!?", plain, re.I
        )
        if match:
            return {"registrationState": "已截止", "url": url, "evidence": match[0]}
    if host != "hackathon.ugnas.com":
        return {}
    match = re.search(
        r"报名与开发期\s*"
        + DATE
        + r"\s*[—–至~-]+\s*(?:(20\d{2})[年./-])?(\d{1,2})[月./-](\d{1,2})",
        plain,
    )
    if not match:
        return {}
    y, m, d, y2, m2, d2 = match.groups()
    start, end = date_value(y, m, d), date_value(y2 or y, m2, d2)
    if start and end and start <= end:
        return {"open": start, "end": end, "evidence": match.group(0), "url": url}
    return {}


def offer_dates(html, url):
    """Accept one matched event with one explicitly labelled registration offer."""
    events = []

    def visit(node):
        if isinstance(node, list):
            for item in node:
                visit(item)
        elif isinstance(node, dict):
            if node.get("@type") == "Event":
                events.append(node)
            visit(node.get("@graph"))

    for node in BeautifulSoup(html, "html.parser").select(
        'script[type="application/ld+json"]'
    ):
        try:
            visit(json.loads(node.get_text()))
        except (TypeError, ValueError):
            continue
    known = [item for item in CATALOG if item["url"] == url]
    if len(events) != 1 or len(known) != 1:
        return {}
    event = events[0]
    name = event.get("name")
    if not isinstance(name, str) or not any(
        label and label.casefold() in name.casefold()
        for label in (known[0]["name"], known[0].get("display", ""))
    ):
        return {}
    offers = event.get("offers", [])
    if isinstance(offers, dict):
        offers = [offers]
    if (
        not isinstance(offers, list)
        or len(offers) != 1
        or not isinstance(offers[0], dict)
    ):
        return {}
    offer = offers[0]
    if not re.search(
        r"参赛报名|参赛注册|registration", str(offer.get("name", "")), re.I
    ):
        return {}
    a, b = offer.get("validFrom"), offer.get("validThrough")
    try:
        start, end = datetime.fromisoformat(a), datetime.fromisoformat(b)
        if not start.tzinfo or not end.tzinfo or end < start:
            return {}
    except (TypeError, ValueError):
        return {}
    start, end = start.astimezone(CN), end.astimezone(CN)
    return {
        "open": start.date().isoformat(),
        "end": end.date().isoformat(),
        "startTime": start.isoformat(),
        "endTime": end.isoformat(),
        "url": url,
        "evidence": f"{name} · {offer['name']} · {a} – {b}",
    }


def article_window(source, link, title, content):
    """Accept an explicit registration interval for a single named competition."""
    records = [e for e in CATALOG if e["url"] == source]
    if len(records) != 1 or "报名" not in title:
        return {}
    entry = records[0]
    aliases = [entry["name"], entry.get("display", "")]
    norm = lambda s: re.sub(r'[“”"·\s]', "", s).casefold()
    if not any(len(norm(a)) >= 4 and norm(a) in norm(title) for a in aliases):
        return {}
    scoped = r"赛区|省赛|校赛|校内|初赛|决赛|选拔赛|专项赛|赛道|资格赛|培训|教师|取消|暂停|延期|补报"
    if re.search(scoped, title) or re.search(r"暂停报名|取消报名|报名延期", content):
        return {}
    stamp = r"(?:\s*(\d{1,2}[:：]\d{2}))?"
    ending = r"(?:(20\d{2})[年./-])?(\d{1,2})[月./-](\d{1,2})日?"
    pattern = (
        r"(?:网上|线上|参赛)?报名时间\s*[：:为]?\s*"
        + DATE
        + r"日?"
        + stamp
        + r"\s*[—–至~－-]+\s*"
        + ending
        + stamp
    )
    windows = list(re.finditer(pattern, content))
    if len(windows) != 1:
        return {}
    match = windows[0]
    if re.match(
        r"\s*(?:\d|上午|中午|下午|晚上|凌晨|[（(][^，。]{0,12}(?:时|点|[:：]\d))",
        content[match.end() :],
    ):
        return {}
    y, m, d, t, y2, m2, d2, t2 = match.groups()
    a, b = date_value(y, m, d), date_value(y2 or y, m2, d2)
    if not a or not b or a > b or b < datetime.now(CN).date().isoformat():
        return {}
    result = {
        "open": a,
        "end": b,
        "url": link,
        "evidence": match.group(0),
        "article": True,
        "scope": title,
    }
    for key, day, clock in (("startTime", a, t), ("endTime", b, t2)):
        if not clock:
            continue
        try:
            dt = datetime.strptime(
                day + " " + clock.replace("：", ":"), "%Y-%m-%d %H:%M"
            )
        except ValueError:
            return {}
        result[key] = dt.replace(tzinfo=CN).isoformat()
    return result


def feed_notices(data, base):
    root = ElementTree.fromstring(data)
    items = {}
    for node in list(root.findall(".//item")) + list(root.findall(".//{*}entry")):
        title = clean(node.findtext("{*}title", ""))
        link = node.find("{*}link")
        if link is None or not title:
            continue
        url = urljoin(base, link.get("href") or link.text or "")
        if not same_site(base, url) or url == base:
            continue
        stamp = (
            node.findtext("{*}pubDate")
            or node.findtext("{*}published")
            or node.findtext("{*}updated")
            or ""
        )
        try:
            try:
                dt = datetime.fromisoformat(stamp)
            except ValueError:
                dt = parsedate_to_datetime(stamp)
            published = (dt.astimezone(CN) if dt.tzinfo else dt).date().isoformat()
        except (ValueError, TypeError, OverflowError):
            published = ""
        items[url] = {"title": title[:200], "published": published}
        if len(items) >= 24:
            break
    return items


def portal_notices(url, portal):
    identity, category = portal
    landing = urljoin(url, "/home/homepage")

    def public_data(path):
        endpoint = urljoin(url, path)
        if not allowed(endpoint):
            raise ValueError("主办方限制读取公告接口")
        status, payload, _, _ = request(endpoint, url, {"Referer": landing})
        if status != 200:
            raise ValueError(f"公告接口 HTTP {status}")
        obj = json.loads(payload)
        if (
            not isinstance(obj, dict)
            or obj.get("code") != 0
            or not isinstance(obj.get("data"), dict)
        ):
            raise ValueError("公告接口响应异常")
        return obj["data"]

    root = "/prod-api/home/competition/"
    round_info = public_data(root + "competition/lastRound")
    group = round_info.get("groupName") or ""
    if identity not in group:
        raise ValueError("主办方公告与目录赛事不符")
    records = public_data(
        root + f"news/website/page?pageNum=1&pageSize=24&newsType={category}"
    ).get("records")
    if not isinstance(records, list):
        raise ValueError("主办方公告列表待核实")
    entries = {}
    for row in records:
        title = clean(row.get("newsTitle") or "")
        if not title or not row.get("newsId"):
            continue
        body = BeautifulSoup(row.get("newsInfo") or "", "html.parser")
        body_text = clean(body.get_text(" ", strip=True))
        attachments = [
            (f.get("fileName"), f.get("fileUrl") or "")
            for f in row.get("newsFiles") or []
        ]
        # Prefer the actual published notice attachment when there is one.
        link = next(
            (
                u
                for _, u in attachments
                if urlsplit(u).scheme == "https"
                and urlsplit(u).netloc == "oss.moocollege.com"
                and not urlsplit(u).query
            ),
            landing,
        )
        stamp = re.match(DATE, row.get("publishTime") or "")
        entries["notice:" + str(row["newsId"])] = {
            "title": title,
            "url": link,
            "published": date_value(*stamp.groups()) if stamp else "",
            "bodyHash": digest(
                dump(
                    [
                        body_text,
                        attachments,
                        [a["href"] for a in body.select("a[href]")],
                    ]
                )
            ),
        }
    if not entries:
        raise ValueError("主办方本轮未返回公告")
    dates = {}
    settings = public_data("/prod-api/web/competitionWebsite/getWebsiteSetting")
    if identity not in (settings.get("groupName") or ""):
        raise ValueError("官网赛程与目录赛事不符")
    stages = []
    for step in settings.get("scheduleSetting") or []:
        name = clean(step.get("name") or "")
        if not name:
            continue
        period = step.get("timeRangeName") or " 至 ".join(
            str(s) for s in (step.get("value"), step.get("secValue")) if s
        )
        stages.append(name + (" · " + period if period else ""))
        # This portal explicitly distinguishes preregistration and formal entry.
        if urlsplit(url).hostname == "wlsycx.moocollege.com":
            window = re.fullmatch(
                DATE + r"日?\s*[-至—]\s*(\d{1,2})月(\d{1,2})日\s+正式报名", name
            )
            if window:
                a, b = (
                    date_value(*window.groups()[:3]),
                    date_value(window[1], window[4], window[5]),
                )
                if a and b and a <= b:
                    dates.update(
                        open=a,
                        end=b,
                        url=landing,
                        evidence=name,
                        scope=round_info.get("competitionName") or group,
                    )
    if stages:
        dates["stages"] = stages[:20]
    return group, entries, dates


def raicom_notices(url):
    endpoint = "https://service.raicom.com.cn/doc/list?docType=9&page=1"
    if not allowed(endpoint):
        raise ValueError("主办方限制读取公告接口")
    status, raw, _, _ = request(endpoint, endpoint)
    if status != 200:
        raise ValueError(f"公告接口 HTTP {status}")
    data = json.loads(raw)
    if (
        not isinstance(data, dict)
        or data.get("code") != 0
        or not isinstance(data.get("data"), list)
    ):
        raise ValueError("睿抗公告接口响应异常")
    entries = {}
    for row in data["data"]:
        title = row.get("docname") or ""
        if not row.get("id") or not matches_official("c40", title):
            continue
        timestamp = row.get("created")
        published = (
            datetime.fromtimestamp(timestamp / 1000, CN).date().isoformat()
            if isinstance(timestamp, int) and 0 < timestamp < 4102444800000
            else ""
        )
        entries["notice:" + str(row["id"])] = {
            "title": title,
            "published": published,
            "url": url,
        }
    if not entries:
        raise ValueError("睿抗本轮未返回赛事公告")
    return "睿抗机器人开发者大赛", entries, {}


def poll(url, retry_timeout=True):
    checked = now()
    with connection() as db:
        prev = db.execute("SELECT * FROM monitor WHERE url=?", (url,)).fetchone()
    try:
        if not allowed(url):
            raise ValueError("站点限制自动采集")
        headers = {}
        old = json.loads(prev["snapshot"] or "{}") if prev else {}
        rendered = old.get("rendered", False)
        portal = MOOC_PORTALS.get(urlsplit(url).hostname)
        raicom = urlsplit(url).hostname == "www.raicom.com.cn"
        edition_reader = EDITION_READERS.get(urlsplit(url).hostname)
        if (
            not portal
            and not raicom
            and not edition_reader
            and not rendered
            and old.get("parser") == PARSER_VERSION
            and prev
            and prev["success"]
        ):
            if prev["etag"]:
                headers["If-None-Match"] = prev["etag"]
            if prev["modified"]:
                headers["If-Modified-Since"] = prev["modified"]
        status, buf, response_headers, final = request(url, url, headers)
        if edition_reader:
            if status != 200:
                raise ValueError(f"主办方栏目 HTTP {status}")

            def read_notice(link):
                if not same_site(url, link) or not allowed(link):
                    raise ValueError("公告来源待核实")
                code, raw, _, _ = request(link, url)
                if code != 200:
                    raise ValueError(f"公告 HTTP {code}")
                return BeautifulSoup(raw, "html.parser")

            title, entries, dates = edition_reader(
                final, BeautifulSoup(buf, "html.parser"), read_notice
            )
            entries = {
                link: item for link, item in entries.items() if same_site(url, link)
            }
            pages = {}
            fingerprint = digest(dump(entries))
        elif (portal or raicom) and status in (200, 304):
            title, entries, dates = (
                portal_notices(url, portal) if portal else raicom_notices(url)
            )
            pages = {}
            fingerprint = digest(dump(entries))
        elif status == 304 and prev:
            entries, pages, fingerprint, dates = (
                old.get("root", old["entries"]),
                old.get("pages", {}),
                prev["digest"],
                json.loads(prev["dates"] or "{}"),
            )
            title = old.get("title", "")
        else:
            if status != 200:
                raise ValueError(f"HTTP {status}")
            if buf.startswith(b"%PDF-"):
                plain, tracks = pdf_windows(buf, url)
                title, entries, dates = (
                    "蓝桥杯当届报名及缴费通知",
                    {},
                    {"tracks": tracks},
                )
            else:
                try:
                    title, plain, entries = parse_page(buf, final)
                    if not entries and (
                        urlsplit(url).hostname
                        in ("cid.nju.edu.cn", "www.robocom.com.cn")
                        or re.search(
                            rb'(?:id=["\x27](?:app|root|__next)["\x27]|ng-app=)',
                            buf,
                            re.I,
                        )
                    ):
                        raise ValueError("需要渲染公告")
                except ValueError:
                    if b"<script" not in buf.lower() or BAD.search(
                        BeautifulSoup(buf, "html.parser").get_text()[:250]
                    ):
                        raise
                    try:
                        buf = rendered_page(final)
                        rendered = True
                        title, plain, entries = parse_page(buf, final)
                    except Exception as exc:
                        raise ValueError("动态页面待适配") from exc
                dates = edition_dates(url, plain) or offer_dates(buf, url)
            fingerprint = digest(
                dump(entries) if entries else clean(VIEW_COUNT.sub("", plain))
            )
            pages = dict(old.get("pages", {}))
        root_entries = entries.copy()
        # A homepage may be cached while the linked announcement index changes.
        indexes = old.get("indexes", []) if status == 304 else []
        feed = old.get("feed", "") if status == 304 else ""
        if (
            not portal
            and not raicom
            and not edition_reader
            and status != 304
            and not (isinstance(buf, bytes) and buf.startswith(b"%PDF-"))
        ):
            document = BeautifulSoup(buf, "html.parser")
            alternate = document.select_one(
                'link[type="application/rss+xml"][href],link[type="application/atom+xml"][href]'
            )
            if alternate:
                candidate = urljoin(final, alternate["href"])
                if same_site(url, candidate):
                    feed = candidate
            for a in document.select("a[href]"):
                caption = clean(a.get_text(strip=True))
                older_page = urlsplit(
                    url
                ).hostname == "www.ccen.com.cn" and caption in ("下页", "下一页")
                if older_page or caption in (
                    "通知公告",
                    "赛事公告",
                    "大赛通知",
                    "竞赛通知",
                    "赛事动态",
                    "大赛动态",
                    "竞赛公告",
                    "新闻动态",
                    "赛事资讯",
                    "大赛资讯",
                    "最新资讯",
                    "大赛最新通知",
                    "大赛通知公告",
                    "大广赛新闻",
                    "See all news",
                ):
                    link = urljoin(final, a["href"]).split("#")[0]
                    if same_site(url, link) and link != final and link not in indexes:
                        if older_page:
                            indexes.insert(0, link)
                        else:
                            indexes.append(link)
        for index in indexes[:2]:
            try:
                if not allowed(index):
                    continue
                code, listing, _, base = request(index, url)
                if code == 200:
                    _, _, more = parse_page(listing, base)
                    entries = {**entries, **more}
            except (requests.RequestException, ValueError):
                continue
        if feed:
            try:
                if allowed(feed):
                    code, xml, _, base = request(feed, url)
                    if code == 200:
                        entries = {**feed_notices(xml, base), **entries}
            except (requests.RequestException, ValueError, ElementTree.ParseError):
                pass
        # Follow confirmed organiser notices even when a landing page omits its archive.
        archive_count = len(entries)
        for event in (e for e in CATALOG if e["url"] == url):
            for pinned in event.get("watchNotices", []):
                if not same_site(url, pinned):
                    continue
                try:
                    if not allowed(pinned):
                        continue
                    code, raw, _, resolved = request(pinned, url)
                    if code != 200:
                        continue
                    doc = BeautifulSoup(raw, "html.parser")
                    node = doc.select_one(
                        "article,.v_news_content,.wp_articlecontent,.article-content,#vsb_content,.TRS_Editor,.content"
                    )
                    headline = clean(doc.title.get_text()) if doc.title else ""
                    if not node or event["name"] not in headline:
                        continue
                    body = clean(node.get_text(" ", strip=True))
                    stamp = re.match(DATE, body)
                    entries[pinned] = {
                        "title": headline,
                        "url": resolved,
                        "published": date_value(*stamp.groups()) if stamp else "",
                        "bodyHash": digest(
                            dump([body, [a["href"] for a in node.select("a[href]")]])
                        ),
                    }
                except (requests.RequestException, ValueError):
                    continue
        scoped = [e for e in CATALOG if e["url"] == url]
        if scoped and all(e["id"] in EVENT_SCOPES for e in scoped):
            entries = {
                key: item
                for key, item in entries.items()
                if any(matches_official(e["id"], item["title"]) for e in scoped)
            }
        updates = []
        for link, item in entries.items():
            previous = old.get("entries", {}).get(link)
            if previous != item:
                revised = (
                    previous
                    and item.get("bodyHash")
                    and previous.get("bodyHash") != item["bodyHash"]
                )
                signature = digest(
                    dump([link, item["title"], item.get("bodyHash", "")])
                )
                updates.append(
                    (
                        item.get("url", link),
                        item["title"] + ("（正文更新）" if revised else ""),
                        signature,
                        item["published"],
                    )
                )
        # Re-read the newest article and up to two registration notices, even on 304.
        if dates.get("article"):
            dates = {}
        candidates = [] if edition_reader else list(entries)[:1]
        registration_links = [
            link for link, notice in entries.items() if "报名" in notice["title"]
        ]
        registration_links.sort(
            key=lambda link: entries[link]["published"], reverse=True
        )
        if not dates and not edition_reader:
            candidates.extend(registration_links[:2])
        windows = []
        for link in dict.fromkeys(candidates):
            if (
                urlsplit(link).scheme not in ("http", "https")
                or urlsplit(link).fragment
            ):
                continue
            if re.search(r"\.(pdf|docx?|zip)(?:\?|$)", link, re.I):
                continue
            try:
                if not allowed(link):
                    continue
                code, article, _, _ = request(link, url)
                if code != 200:
                    continue
                body = BeautifulSoup(article, "html.parser")
                node = body.select_one(
                    "article,.v_news_content,.wp_articlecontent,.article-content,#vsb_content,.TRS_Editor"
                )
                if not node:
                    continue
                article_text = clean(node.get_text(" ", strip=True))
                fp = digest(clean(VIEW_COUNT.sub("", article_text)))
                if not dates:
                    window = article_window(
                        url, link, entries[link]["title"], article_text
                    )
                    if window:
                        windows.append(window)
                if link in pages and pages[link] != fp:
                    updates.append(
                        (link, entries[link]["title"] + "（正文更新）", fp, "")
                    )
                pages[link] = fp
            except (requests.RequestException, ValueError):
                continue
        if (
            windows
            and len(
                {
                    (w["open"], w["end"], w.get("startTime"), w.get("endTime"))
                    for w in windows
                }
            )
            == 1
        ):
            dates = windows[0]
        if not entries and (not prev or fingerprint != prev["digest"]):
            updates.append(
                (
                    final,
                    (title or "赛事官网")
                    + (
                        " · 页面内容更新" if prev and prev["success"] else " · 首次收录"
                    ),
                    fingerprint,
                    "",
                )
            )
        last_dates = json.loads(prev["dates"] or "{}") if prev else {}
        if prev and prev["success"] and last_dates != dates:
            updates.append(
                (
                    final,
                    (title or "赛事官网")
                    + (" · 官方赛期信息变更" if last_dates else " · 首次读到官方赛期"),
                    digest("dates:" + dump(dates)),
                    "",
                )
            )
        health = "已同步" if entries or dates else "仅页面变更"
        snapshot = dump(
            {
                "title": title,
                "root": root_entries,
                "entries": entries,
                "rendered": rendered,
                "feed": feed,
                "indexes": indexes[:2],
                "knownOnly": not archive_count
                and bool(entries)
                and any(e.get("watchNotices") for e in scoped),
                "parser": PARSER_VERSION,
                "pages": {k: v for k, v in pages.items() if k in entries},
            }
        )
        with connection(True) as db:
            latest = db.execute(
                "SELECT checked FROM monitor WHERE url=?", (url,)
            ).fetchone()
            if latest and latest["checked"] and latest["checked"] > checked:
                return
            for event in scoped:
                if prev and prev["success"]:
                    record_deadlines(db, event, last_dates, prev["success"])
                record_deadlines(db, event, dates, checked)
            for link, text, fp, pub in updates:
                db.execute(
                    "INSERT OR IGNORE INTO news(source,url,title,kind,found,fingerprint,published,baseline) VALUES(?,?,?,?,?,?,?,?)",
                    (
                        url,
                        link,
                        text,
                        kind(text),
                        checked,
                        fp,
                        pub,
                        int(
                            not prev
                            or not prev["success"]
                            or old.get("parser") != PARSER_VERSION
                        ),
                    ),
                )
            db.execute(
                "INSERT OR REPLACE INTO monitor VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    url,
                    checked,
                    checked,
                    health,
                    response_headers.get("ETag")
                    or (prev["etag"] if status == 304 else None),
                    response_headers.get("Last-Modified")
                    or (prev["modified"] if status == 304 else None),
                    fingerprint,
                    snapshot,
                    dump(dates),
                ),
            )
            db.execute("UPDATE revision SET n=n+1")
    except Exception as exc:
        timeout = isinstance(exc, requests.Timeout) or (
            isinstance(exc, requests.ConnectionError)
            and "timed out" in str(exc).lower()
        )
        if timeout and retry_timeout:
            time.sleep(1)
            return poll(url, retry_timeout=False)
        health = (
            str(exc)[:65]
            if isinstance(exc, ValueError)
            and not isinstance(exc, requests.RequestException)
            else "连接超时"
            if timeout
            else "TLS 连接失败"
            if isinstance(exc, requests.exceptions.SSLError)
            else "连接失败"
            if isinstance(exc, requests.RequestException)
            else "采集响应解析异常"
        )
        with connection(True) as db:
            db.execute(
                """INSERT INTO monitor(url,checked,health) VALUES(?,?,?)
                        ON CONFLICT(url) DO UPDATE SET checked=excluded.checked,health=excluded.health
                        WHERE monitor.checked IS NULL OR monitor.checked<=excluded.checked""",
                (url, checked, health),
            )
            db.execute("UPDATE revision SET n=n+1")


def run(once=False):
    setup()
    feed_worker = threading.Thread(
        target=run_feeds, args=(once,), name="competition-public-feeds", daemon=True
    )
    feed_worker.start()
    directory_worker = threading.Thread(
        target=run_feeds, args=(once, True), name="competition-directory", daemon=True
    )
    directory_worker.start()
    bulletin_worker = threading.Thread(
        target=run_bulletins, args=(once,), name="competition-universities", daemon=True
    )
    bulletin_worker.start()
    groups = {}
    for e in sorted(CATALOG, key=lambda e: e["id"] not in ("ugnas", "c25", "c05")):
        if e["url"]:
            groups.setdefault(urlsplit(e["url"]).hostname, set()).add(e["url"])

    def fetch_group(urls):
        for url in sorted(urls):
            poll(url)

    while True:
        with ThreadPoolExecutor(max_workers=10) as pool:
            list(pool.map(fetch_group, groups.values()))
        if once:
            feed_worker.join()
            directory_worker.join()
            bulletin_worker.join()
            return
        time.sleep(INTERVAL)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    run(once=parser.parse_args().once)
