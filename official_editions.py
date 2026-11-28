"""Read the current edition and its registration notice on two organisers' public sites."""

import hashlib
import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urljoin

from bs4 import BeautifulSoup


YEAR = r"20\d{2}"
CHINESE_DAY = r"(20\d{2})年(\d{1,2})月(\d{1,2})日"
MOE_TITLE = re.compile(r"教育部关于举办中国国际大学生创新大赛[（(](20\d{2})[）)]的通知")
SURVEY_EDITION = r"第[一二三四五六七八九十百零〇\d]+届"
SURVEY_NAME = "全国大学生市场调查与分析大赛"
CN = timezone(timedelta(hours=8))


def day(year, month, number):
    return date(int(year), int(month), int(number)).isoformat()


def compact(node):
    return re.sub(r"\s+", "", node.get_text(strip=True)) if node else ""


def rows(root, base, selector, keep):
    entries = {}
    for a in root.select(selector):
        title = (a.get("title") or a.get_text(" ", strip=True)).strip()
        if not keep(title):
            continue
        parent = a.find_parent(["dd", "li"])
        stamp = re.search(r"(20\d{2})[-/](\d{1,2})[-/](\d{1,2})", compact(parent))
        entries[urljoin(base, a["href"])] = {
            "title": title,
            "published": day(*stamp.groups()) if stamp else "",
        }
    return entries


def check_article(link, entries, read, title, selector):
    doc = read(link)
    content = doc.select_one(selector)
    if re.sub(r"\s+", "", title) not in compact(doc.title) or not content:
        raise ValueError("公告标题或正文与当届赛事不符")
    entries[link]["bodyHash"] = hashlib.sha256(compact(content).encode()).hexdigest()
    return content


def pending_revision(titles):
    return any(
        re.search(r"延期|延长|调整|变更|暂停|恢复|补充|更正|勘误", t)
        and re.search(r"报名|赛程|参赛时间", t)
        for t in titles
    )


def innovation(url, listing, read):
    entries = rows(
        listing, url, "#list a[href]", lambda t: "中国国际大学生创新大赛" in t
    )
    editions = [
        (m[1], link)
        for link, row in entries.items()
        if (m := MOE_TITLE.fullmatch(row["title"]))
    ]
    if not editions:
        raise ValueError("教育部栏目缺少赛事举办通知")
    year = max(y for y, _ in editions)
    latest = [link for y, link in editions if y == year]
    if len(latest) != 1:
        raise ValueError("当届赛事举办通知待核实")
    link = latest[0]
    title = entries[link]["title"]
    content = check_article(link, entries, read, title, "#downloadContent")
    scope = f"中国国际大学生创新大赛（{year}）· 全国大学生创业服务网报名项目"
    dates = {"scope": scope, "edition": year}
    if re.search(
        r"国际参赛项目[^。]{0,100}进行报名[^。]{0,80}具体安排另行通知", compact(content)
    ):
        dates["stages"] = ["国际参赛项目使用单独报名入口，报名安排以国际参赛通知为准。"]
    if pending_revision(
        r["title"]
        for r in entries.values()
        if year in r["title"] or not re.search(YEAR, r["title"])
    ):
        return title, entries, dates
    pattern = (
        r"报名系统开放时间为"
        + CHINESE_DAY
        + r"[，,]报名截止时间为(?:(20\d{2})年)?(\d{1,2})月(\d{1,2})日"
        r"(\d{1,2})时(?:(\d{1,2})分)?[。；;]"
    )
    matches = [m for p in content.select("p") for m in re.finditer(pattern, compact(p))]
    if len(matches) == 1 and matches[0][1] == year:
        m = matches[0]
        start = day(*m.groups()[:3])
        end = datetime(
            int(m[4] or year),
            int(m[5]),
            int(m[6]),
            int(m[7]),
            int(m[8] or 0),
            tzinfo=CN,
        )
        if start <= end.date().isoformat():
            dates.update(
                open=start,
                end=end.date().isoformat(),
                endTime=end.isoformat(),
                evidence=m[0],
                url=link,
                edition=year,
                scopeLabel="创业服务网报名项目",
            )
    return title, entries, dates


def survey(url, home, read):
    topics = {
        urljoin(url, a["href"])
        for a in home.select("a[href]")
        if compact(a) == "调查分析技能大赛"
    }
    if len(topics) != 1:
        raise ValueError("学会官网的当届赛事入口待核实")
    topic_url = topics.pop()
    topic = read(topic_url)
    m = re.search(SURVEY_EDITION + SURVEY_NAME, compact(topic.title))
    if not m:
        raise ValueError("学会专题页缺少赛事届次")
    edition = m[0]
    notices = {
        urljoin(topic_url, a["href"])
        for a in topic.select("h4 a[href]")
        if "大赛通知" in compact(a.parent)
    }
    if len(notices) != 1:
        raise ValueError("当届大赛通知栏目待核实")
    index = notices.pop()
    page = read(index)
    entries = {}
    for _ in range(3):
        entries.update(
            rows(
                page,
                index,
                "li a[href]",
                lambda t: (
                    ("市调大赛" in t or "市场调查与分析大赛" in t) and "教师" not in t
                ),
            )
        )
        eligible = [
            link
            for link, row in entries.items()
            if re.fullmatch(
                r"关于(?:举办)?(?:[“「][^”」]{1,20}[”」])?"
                + re.escape(edition)
                + "的通知",
                row["title"],
            )
        ]
        if eligible:
            break
        more = next((a for a in page.select("a[href]") if compact(a) == "下一页"), None)
        if not more or urljoin(index, more["href"]) == index:
            break
        index = urljoin(index, more["href"])
        page = read(index)
    if not entries:
        raise ValueError("当届市调大赛未读到公告")
    dates = {"scope": edition, "edition": edition}
    if len(eligible) != 1 or pending_revision(r["title"] for r in entries.values()):
        return edition, entries, dates
    link = eligible[0]
    content = check_article(link, entries, read, entries[link]["title"], ".tjxqnr")
    paragraphs = [compact(p) for p in content.select("p")]

    def unique(pattern):
        found = [m for p in paragraphs for m in re.finditer(pattern, p)]
        return found[0] if len(found) == 1 else None

    base = unique(r"参赛报名[：:]即日起至" + CHINESE_DAY + "[。；;]")
    extension = unique(
        r"研究生组[&＆、和及]在华留学生组[，,]学生参赛报名截止日期可延到"
        + CHINESE_DAY
        + "[。；;]"
    )
    start = entries[link]["published"]
    if base and extension and start:
        normal, late = day(*base.groups()), day(*extension.groups())
        if start <= normal <= late:
            dates["groups"] = {
                key: dict(
                    open=start,
                    end=end,
                    url=link,
                    edition=edition,
                    scope=f"{edition} · {label}",
                    evidence=source,
                )
                for key, end, label, source in (
                    ("college", normal, "本科组、专科组", base[0]),
                    ("graduate", late, "研究生组、在华留学生组", extension[0]),
                )
            }
    return edition, entries, dates
