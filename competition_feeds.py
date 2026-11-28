"""Event-specific public RSS coverage, kept separate from registration evidence."""

import ipaddress
import json
import re
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from xml.etree import ElementTree

import requests
from bs4 import BeautifulSoup

from storage import CATALOG, connection, now

# Distinctive names used by publishers. Shared brands require track-specific wording.
TERMS = {
    "c01": ("中国国际大学生创新大赛",),
    "c02": ("全国大学生课外学术科技作品竞赛",),
    "c03": ("中国大学生创业计划竞赛", "中国大学生创业计划大赛"),
    "c04": ("国际大学生程序设计竞赛", "ICPC"),
    "c12": ("三创赛",),
    "c15": ("全国大学生外语能力大赛", "外研社国才杯"),
    "c16": ("华灿奖",),
    "c17": ("全国大学生创新年会",),
    "c19": ("全国大学生机器人大赛", "RoboMaster"),
    "c21": ("先进成图技术与产品信息建模创新大赛",),
    "c23": ("中国智能制造挑战赛",),
    "c27": ("蓝桥杯",),
    "c28": ("中国高校设计学科师生优秀作品展",),
    "c34": ("全国高校数字艺术设计大赛",),
    "c37": ("RoboCup机器人世界杯中国赛",),
    "c38": ("中国软件杯",),
    "c40": ("睿抗机器人开发者大赛",),
    "c41": ("大唐杯",),
    "c44": ("全国大学生生命科学竞赛",),
    "c48": ("学创杯",),
    "c50": ("中国好创意",),
    "c53": ("21世纪杯",),
    "c55": ("全国大学生金融科技创新大赛",),
    "c57": ("全国高校学生跨文化能力大赛",),
    "c58": ("百度之星程序设计大赛",),
    "c64": ("大学生花园设计建造竞赛",),
    "c68": ("全国大学生统计建模大赛", "全国大学生统计建模竞赛"),
    "c72": ("税收风险管控案例大赛",),
    "c73": ("企业竞争模拟大赛", "企业模拟竞赛"),
    "c78": ("科云杯",),
    "c80": ("RoboTac",),
    "c82": ("世界技能大赛全国选拔赛", "世界技能大赛中国选拔赛"),
    "c83": ("金砖国家技能发展与技术创新大赛",),
    "c84": ("码蹄杯",),
    "ugnas": ("绿联AI NAS黑客松", "绿联AI NAS大赛"),
}


def terms(event):
    return TERMS.get(event["id"], (event["name"],))


def feed_url(event):
    label = "第十八届蓝桥杯" if event.get("track") else terms(event)[0]
    return "https://www.bing.com/news/search?" + urlencode(
        {"q": '"' + label + '"', "format": "rss", "setlang": "zh-cn"}
    )


def directory_url(event):
    label = "第十八届蓝桥杯" if event.get("track") else terms(event)[0]
    return "https://apiv4buffer.saikr.com/api/pc/search/info?" + urlencode(
        {"type": 0, "keyword": label, "page": 1}
    )


def directory_date(value):
    if not isinstance(value, int) or not 0 < value < 4102444800:
        return ""
    return (
        datetime.fromtimestamp(value, timezone(timedelta(hours=8))).date().isoformat()
    )


def read_listings(raw, event):
    obj = json.loads(raw)
    data = obj.get("data") if isinstance(obj, dict) and obj.get("code") == 200 else None
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("list"), list)
        or not data.get("keyword")
    ):
        raise ValueError("平台检索响应异常")
    result = {}
    for item in data["list"]:
        title = (item.get("contest_name") or "").strip()
        path = (item.get("contest_url") or "").strip()
        link = urljoin("https://www.saikr.com/", path)
        if (
            urlsplit(link).netloc != "www.saikr.com"
            or urlsplit(link).scheme != "https"
            or not relevant(event, title)
        ):
            continue
        if not re.fullmatch(r"/(?:vse|c|vs)/[\w/-]+", urlsplit(link).path):
            continue
        start = directory_date(item.get("regist_start_time"))
        end = directory_date(item.get("regist_end_time"))
        result[link] = (title[:320], str(item.get("organiser") or "")[:280], start, end)
    return result


def normalize(value):
    return re.sub(r"[^\w]+", "", unicodedata.normalize("NFKC", value).casefold())


def relevant(event, text):
    value = normalize(text)
    if event.get("track"):
        tracks = {
            "blue-tech": ("软件赛", "电子赛", "鸿蒙应用开发"),
            "blue-design": ("视觉艺术设计", "数字科技创新"),
            "blue-ip": ("主视觉", "ip文创设计"),
        }
        return "第十八届蓝桥杯" in value and any(
            normalize(term) in value
            for term in tracks.get(event["id"], (event["track"],))
        )
    return any(normalize(label) in value for label in terms(event))


BULLETINS = {
    "https://pec.xjtu.edu.cn/cxcy/js/jstz.htm": "西安交通大学实践教学中心",
    "https://jwc.shnu.edu.cn/17030/": "上海师范大学教务处",
    "https://cxcy.tust.edu.cn/scfhzx/jsgg/": "天津科技大学创新创业中心",
    "https://cxcyxy.cdu.edu.cn/jyjx/xkjs.htm": "成都大学创新创业学院",
    "https://iie.ahut.edu.cn/": "安徽工业大学创新创业学院",
}


def poll_bulletin(index, publisher):
    from monitor import allowed, parse_page, request, same_site

    checked = now()
    page = index
    seen = set()
    try:
        # Follow the publisher's pagination. The first page always receives priority.
        for _ in range(3):
            if page in seen or not allowed(page):
                if not seen:
                    raise ValueError("高校来源限制读取")
                break
            seen.add(page)
            status, raw, _, final = request(page, index)
            if status != 200:
                raise ValueError(f"高校来源 HTTP {status}")
            _, _, entries = parse_page(raw, final)
            with connection(True) as db:
                for key, notice in entries.items():
                    link = notice.get("url", key)
                    if not same_site(index, link):
                        continue
                    for event in CATALOG:
                        if relevant(event, notice["title"]):
                            db.execute(
                                """INSERT INTO coverage_story VALUES(?,?,?,?,?,?)
                                ON CONFLICT(event,url) DO UPDATE SET title=excluded.title,published=excluded.published,publisher=excluded.publisher""",
                                (
                                    event["id"],
                                    link,
                                    publisher,
                                    notice["title"],
                                    notice["published"],
                                    checked,
                                ),
                            )
            doc = BeautifulSoup(raw, "html.parser")
            nxt = next(
                (
                    a
                    for a in doc.select("a[href]")
                    if (a.get("title") or a.get_text(strip=True)) in ("下一页", "下页")
                ),
                None,
            )
            if not nxt:
                break
            page = urljoin(final, nxt["href"])
            if not same_site(index, page):
                break
        health = "已检查"
    except (requests.RequestException, ValueError) as exc:
        health = (
            "高校来源连接失败"
            if isinstance(exc, requests.RequestException)
            else str(exc)[:65]
        )
    with connection(True) as db:
        db.execute(
            """INSERT INTO bulletin_check VALUES(?,?,?,?) ON CONFLICT(url) DO UPDATE SET checked=excluded.checked,
            success=coalesce(excluded.success,bulletin_check.success),health=excluded.health""",
            (index, checked, checked if health == "已检查" else None, health),
        )
        db.execute("UPDATE revision SET n=n+1")


def run_bulletins(once=False):
    while True:
        for index, publisher in BULLETINS.items():
            poll_bulletin(index, publisher)
        if once:
            return
        time.sleep(3600)


def article_url(link):
    try:
        parsed = urlsplit(link)
        if (
            parsed.hostname in ("bing.com", "www.bing.com")
            and parsed.path == "/news/apiclick.aspx"
        ):
            link = parse_qs(parsed.query).get("url", [""])[0]
            parsed = urlsplit(link)
        host = parsed.hostname or ""
        if (
            parsed.scheme not in ("http", "https")
            or "." not in host
            or parsed.username is not None
            or host.endswith(".bing.com")
            or host == "bing.com"
            or parsed.port not in (None, 80, 443)
            or re.search(r"[\s\\\x00-\x1f]", link)
        ):
            return ""
        try:
            if not ipaddress.ip_address(host).is_global:
                return ""
        except ValueError:
            pass
        return link.split("#")[0]
    except ValueError:
        return ""


def read_items(xml, event):
    channel = ElementTree.fromstring(xml).find("channel")
    if channel is None or channel.find("title") is None:
        raise ValueError("订阅响应格式异常")
    found = {}
    for node in channel.findall("item")[:80]:
        title = (node.findtext("title") or "").strip()
        url = article_url(node.findtext("link") or "")
        description = BeautifulSoup(
            node.findtext("description") or "", "html.parser"
        ).get_text(" ", strip=True)
        if not url or not title or not relevant(event, title + " " + description):
            continue
        try:
            published = (
                parsedate_to_datetime(node.findtext("pubDate") or "")
                .astimezone(timezone.utc)
                .date()
                .isoformat()
            )
        except (ValueError, TypeError, OverflowError):
            published = ""
        publisher = node.findtext("{*}Source") or urlsplit(url).hostname
        found[url] = (publisher[:150], title[:320], published)
    return found


def poll_feed(url, events, directory=False):
    from monitor import allowed, request

    checked = now()
    retry_after = 0
    try:
        if not allowed(url):
            raise ValueError("订阅限制读取")
        code, data, headers, _ = request(url, url)
        if code in (429, 503):
            retry = headers.get("Retry-After", "")
            try:
                retry_after = max(
                    60,
                    int(retry)
                    if retry.isdigit()
                    else int(parsedate_to_datetime(retry).timestamp() - time.time()),
                )
            except (ValueError, TypeError, OverflowError):
                retry_after = 900
        if code != 200:
            raise ValueError(f"订阅 HTTP {code}")
        reader = read_listings if directory else read_items
        batches = {e["id"]: reader(data, e) for e in events}
        error = ""
    except (requests.RequestException, ValueError, ElementTree.ParseError) as exc:
        error = (
            "订阅连接失败"
            if isinstance(exc, requests.RequestException)
            else str(exc)[:60]
        )
    table = "directory_check" if directory else "coverage_feed"
    with connection(True) as db:
        for e in events:
            eid = e["id"]
            if error:
                db.execute(
                    f"INSERT INTO {table}(event,url,checked,health) VALUES(?,?,?,?) ON CONFLICT(event) DO UPDATE SET url=excluded.url,checked=excluded.checked,health=excluded.health",
                    (eid, url, checked, error),
                )
                continue
            found = batches[eid]
            db.execute(
                f"INSERT OR REPLACE INTO {table} VALUES(?,?,?,?,?,?)",
                (eid, url, checked, checked, "已检查", len(found)),
            )
            if directory:
                for link, values in found.items():
                    db.execute(
                        """INSERT INTO directory_listing VALUES(?,?,?,?,?,?,?,?)
                    ON CONFLICT(event,url) DO UPDATE SET title=excluded.title,organiser=excluded.organiser,starts=excluded.starts,ends=excluded.ends,changed=excluded.changed
                    WHERE (title,organiser,starts,ends) != (excluded.title,excluded.organiser,excluded.starts,excluded.ends)""",
                        (eid, link, *values, checked, checked),
                    )
                continue
            for link, (publisher, title, published) in found.items():
                db.execute(
                    """INSERT INTO coverage_story VALUES(?,?,?,?,?,?) ON CONFLICT(event,url) DO UPDATE SET
                           publisher=excluded.publisher,title=excluded.title,published=excluded.published""",
                    (eid, link, publisher, title, published, checked),
                )
        db.execute("UPDATE revision SET n=n+1")
    return retry_after


def run_feeds(once=False, directory=False):
    build_url = directory_url if directory else feed_url
    table = "directory_check" if directory else "coverage_feed"
    groups = {}
    for e in CATALOG:
        groups.setdefault(build_url(e), []).append(e)
    while True:
        with connection() as db:
            recent = {
                r["event"]: r
                for r in db.execute(f"SELECT event,checked,health FROM {table}")
            }
        for url, events in sorted(
            groups.items(),
            key=lambda pair: min(
                recent[e["id"]]["checked"] if e["id"] in recent else "" for e in pair[1]
            ),
        ):
            if not once and all(
                e["id"] in recent
                and time.time()
                - datetime.fromisoformat(recent[e["id"]]["checked"]).timestamp()
                < (3600 if recent[e["id"]]["health"] == "已检查" else 600)
                for e in events
            ):
                continue
            delay = poll_feed(url, events, directory)
            if delay:
                if once:
                    return
                time.sleep(delay)
                break
            time.sleep(0.5)
        if once:
            return
        time.sleep(60)
