"""Discover student competition announcements from public feeds and authorized platform APIs."""
import hashlib
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup
import solis_store
from solis_store import database
from competition_feeds import article_url

PLATFORMS={"wechat":"公众号","douyin":"抖音","x":"X","organizer":"赛事与高校公告"}
HOSTS={"wechat":("mp.weixin.qq.com",),"douyin":("douyin.com","iesdouyin.com"),"x":("x.com","twitter.com"),
       "organizer":("dev.to","mlh.com","devpost.com","xjtu.edu.cn","shnu.edu.cn")}
DEFAULT_WECHAT="https://wechat2rss.xlab.app/feed/51e92aad2728acdd1fda7314be32b16639353001.xml"
CATEGORIES=(("黑客松",r"黑客松|hackathon"),("数学与建模",r"数学|统计建模|mathematical model"),
            ("创新创业",r"创业|三创赛|entrepreneur|startup"),
            ("商业与社会科学",r"经济|金融|市场调查|商科|财会|电子商务|商业|economics|business"),
            ("自然科学",r"生命科学|物理|化学|生物学|地质|地理|天文|physics|chemistry|biology"),
            ("工程与科技",r"机器人|智能汽车|机械|农业装备|芯片|嵌入式|数字孪生|光电|工程|robot|engineering|FPGA"),
            ("计算机与人工智能",r"计算机|人工智能|软件和信息技术|算法|编程|程序设计|智算|programming|\bAI\b|machine learning"),
            ("艺术与设计",r"艺术|设计|广告|数字媒体|design"),("数学与建模",r"建模|model[l]?ing"))
CONTEST=re.compile(r"竞赛|大赛|挑战赛|比赛|黑客松|锦标赛|hackathon|competition|contest|challenge",re.I)
STUDENT=re.compile(r"大学生|高校学生|在校生|在校.{0,5}(?:学生|本科|研究生)|本科生|研究生|高职学生|专科生|大学院校|高校.{0,4}(?:学子|师生)|university students?|college students?|undergraduates?|postgraduates?|collegiate",re.I)
INVITE=re.compile(r"报名|招募|参赛通知|征集|参赛邀请|开放申请|register|registrations?|sign up|apply|submissions? (?:are )?open|applications? (?:are )?open",re.I)
CLOSED=re.compile(r"获奖名单|圆满(?:落幕|结束)|获奖公示|报名已截止|报名已结束|获奖回顾|winners announced|registration (?:is )?closed|highlights from",re.I)


def classify(title,body):
    text=" ".join((title,body))
    if not CONTEST.search(title+" "+body[:220]) or not INVITE.search(text) or CLOSED.search(title):
        return
    candidates=[s.strip() for s in re.split(r"[。！？\n]|(?<=\.)\s",body+"\n"+title) if STUDENT.search(s)
                and not re.search(r"不(?:面向|接受)|谢绝|不得参赛|not eligible|ineligible|仅限中小学生",s,re.I)]
    def eligibility_score(sentence):
        return (bool(re.search(r"(?:我校|本校|本院)(?:全日制|在校|本科|研究生)|报名面向.{1,15}大学",sentence)),
                bool(re.search(r"全日制|须为|仅限|不得|都有资格|需具备|undergraduates?|postgraduates?",sentence,re.I)),
                bool(re.search(r"面向|招募对象|参赛条件|参赛资格|eligible|open to",sentence,re.I)))
    evidence=max(candidates,key=eligibility_score,default="")
    if not evidence or CLOSED.search(text[:250]) or re.search(r"(?:不接受|不面向|谢绝).{0,10}(?:大学生|在校生|学生)|(?:students?).{0,10}(?:not eligible|ineligible)|仅限(?:小学|中学|高中)|high.school students only",text,re.I):
        return
    category=next((c for field in (title,body[:1000]) for c,p in CATEGORIES if re.search(p,field,re.I)),"综合竞赛")
    quoted=re.search(r"[《「]([^》」]{4,100})[》」]",title)
    core=quoted[1] if quoted and CONTEST.search(quoted[1]) else title
    core=re.sub(r"^(?:【竞赛】|关于(?:举办|开展|组织(?:开展|参加)?|招募)|报名通知[｜|：:]|报名开启[｜|：:])\s*","",core)
    core=re.sub(r"(?:参赛报名通知|报名(?:工作)?的通知|报名(?:通知|启动|开启)|参赛通知|的通知)[！!。\s]*$","",core).strip(" |｜：:！!")
    return core[:180] or title[:180],category,evidence[:300]


def registration_end(body):
    """Extract only explicit Chinese registration windows, respecting a campus-specific cutoff."""
    dated=r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})[日号]"
    ends=[]
    campus=[]
    for line in re.split(r"[。；;，,\n]",re.sub(r"[ \t]+","",body)):
        if not re.search(r"报名(?:及作品提交)?(?:时间|日期|期限|截止|截至)|(?:截至|截止)(?:时间)?[：:]?[\d年月日时点分秒：: -]{5,32}报名",line): continue
        dates=list(re.finditer(dated,line))
        if not dates or not (re.search(r"截止|截至",line) or re.search(r"[—–―－~～至到-]",line[:dates[-1].start()])): continue
        # An undated window without a year could refer to a different edition.
        years=[m[1] for m in dates if m[1]]
        if not years: continue
        last=dates[-1]
        try:
            year=int(last[1] or years[-1])
            if not last[1] and len(dates)>1 and int(last[2])<int(dates[0][2]): year+=1
            day=date(year,int(last[2]),int(last[3])).isoformat()
        except ValueError: continue
        ends.append(day)
        if re.search(r"校内|我校|本校|校赛",line): campus.append(day)
    return max(campus or ends,default="")


def source_link(platform,value):
    try:
        p=urlsplit(value)
        if p.scheme not in ("https","http") or p.username or p.password or not any(
                p.hostname==h or (p.hostname or "").endswith("."+h) for h in HOSTS[platform]):
            return ""
        if platform=="x" and not re.search(r"/status/\d+(?:/|$)",p.path): return ""
        if platform=="douyin" and not re.search(r"/(?:share/)?video/[^/]+",p.path): return ""
        if platform=="wechat" and not (p.path.startswith("/s/") or p.path=="/s" and p.query): return ""
        query=[(k,v) for k,v in parse_qsl(p.query,keep_blank_values=True) if not k.startswith("utm_") and k not in ("from","isappinstalled","scene","sharer_shareinfo")]
        return urlunsplit(("https",p.netloc,p.path,urlencode(query),""))
    except (TypeError,ValueError):
        return ""


def epoch(value):
    if isinstance(value,(int,float)): return int(value)
    if value:
        for parser in (datetime.fromisoformat,parsedate_to_datetime):
            try:
                stamp=parser(value)
                return int((stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)).timestamp())
            except (TypeError,ValueError,OverflowError): pass
    return 0


def read_feed(raw):
    root=ET.fromstring(raw)
    def local(tag): return tag.rsplit("}",1)[-1]
    if local(root.tag) not in ("rss","feed","RDF"): raise ValueError("订阅格式错误")
    rows=[]
    for item in root.iter():
        if local(item.tag) not in ("item","entry"): continue
        fields={local(n.tag):"".join(n.itertext()) for n in item}
        link=fields.get("link") or next((n.get("href","") for n in item if local(n.tag)=="link" and n.get("rel","alternate")=="alternate"),"")
        title=BeautifulSoup(fields.get("title",""),"html.parser").get_text(" ",strip=True)
        raw_body=fields.get("encoded") or fields.get("content") or fields.get("description") or fields.get("summary","")
        body=BeautifulSoup(raw_body,"html.parser").get_text(" ",strip=True)[:8000]
        rows.append((title,body,link,epoch(fields.get("pubDate") or fields.get("published") or fields.get("updated") or fields.get("date"))))
    return rows


def sources():
    path=solis_store.DATA/"competition-feeds.json"
    config=json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    feeds=config.get("feeds",[])
    rows=[(f["platform"],f["name"],"rss",f["url"]) for f in feeds if f.get("platform") in PLATFORMS and f.get("name") and isinstance(f.get("url"),str)]
    if config.get("default_wechat",True):
        rows.append(("wechat","机器之心","rss",DEFAULT_WECHAT))
        rows.append(("wechat","Datawhale","rss","https://wechat2rss.xlab.app/feed/4d620d988cb21cfeefd2263207221f0dc70df9ff.xml"))
        rows.append(("wechat","山东大学（威海）商学院公告所引公众号","campus-wechat","https://shxy.wh.sdu.edu.cn/index/tzgg.htm"))
    if config.get("default_discovery",True):
        rows.extend([("organizer","西安交通大学实践教学中心","campus","https://pec.xjtu.edu.cn/cxcy/js/jstz.htm"),
                     ("organizer","上海师范大学教务处","campus","https://jwc.shnu.edu.cn/17030/"),
                     ("organizer","Major League Hacking · DEV","rss","https://dev.to/feed/mlh")])
        for platform,label,query in [
            ("x","MLHacks、Devpost · X 公开索引","(site:x.com/MLHacks OR site:x.com/devpost) hackathon"),
            ("douyin","大广赛、蓝桥杯 · 抖音公开索引","site:douyin.com/video/ (大广赛 OR 蓝桥杯 OR 大学生) 报名")]:
            url="https://www.bing.com/news/search?"+urlencode({"q":query,"format":"rss"})
            rows.append((platform,label,"index",url))
    for platform in PLATFORMS:
        url=os.getenv("SOLIS_"+platform.upper()+"_FEED")
        if url: rows.append((platform,PLATFORMS[platform]+"订阅","rss",url))
    if os.getenv("SOLIS_X_BEARER_TOKEN"):
        rows.append(("x","X 近期搜索","x","https://api.x.com/2/tweets/search/recent"))
    if os.getenv("SOLIS_DOUYIN_ACCESS_TOKEN") and os.getenv("SOLIS_DOUYIN_OPEN_ID"):
        rows.append(("douyin","抖音授权账号","douyin","https://open.douyin.com/video/list/"))
    return list(dict.fromkeys(rows))


def source_id(source):
    return hashlib.sha256(json.dumps(source,ensure_ascii=False).encode()).hexdigest()


def fetch(source,cursor):
    platform,name,kind,url=source
    if kind=="campus-wechat":
        from monitor import allowed,parse_page,request,same_site
        if not allowed(url): raise ValueError("来源限制读取")
        status,raw,_,final=request(url,url)
        if status!=200: raise ValueError("高校公告不可用")
        _,_,entries=parse_page(raw,final)
        notices=[link for link,n in entries.items() if same_site(url,link) and CONTEST.search(n["title"]) and not CLOSED.search(n["title"])]
        # The college identifies this article as the organizer's registration announcement.
        notices=list(dict.fromkeys(notices[:5]+["https://shxy.wh.sdu.edu.cn/info/1005/28883.htm"]))
        posts=[]
        for link in notices:
            if not allowed(link): continue
            code,body,_,_=request(link,url)
            if code!=200: continue
            doc=BeautifulSoup(body,"html.parser",from_encoding="utf-8")
            article=doc.select_one(".v_news_content")
            stamp=re.search(r"时间[：:]\s*(\d{4})年(\d{1,2})月(\d{1,2})日",doc.get_text(" ",strip=True))
            if not article or not stamp: continue
            day="-".join(n.zfill(2) for n in stamp.groups())
            for a in article.select("a[href]"):
                target=source_link("wechat",a.get("href"))
                title=a.get_text(" ",strip=True)
                if target and CONTEST.search(title) and STUDENT.search(title):
                    posts.append((title,title,target,epoch(day)))
        return posts,""
    if kind=="campus":
        from monitor import allowed,parse_page,request,same_site
        if not allowed(url): raise ValueError("来源限制读取")
        status,raw,_,final=request(url,url)
        if status!=200: raise ValueError("高校公告不可用")
        _,_,entries=parse_page(raw,final)
        posts=[]
        for link,item in entries.items():
            title=item["title"]
            stamp=epoch(item.get("published"))
            if not (same_site(url,link) and STUDENT.search(title) and CONTEST.search(title)
                    and stamp>=time.time()-90*86400): continue
            if CLOSED.search(title):
                posts.append((title,"",link,stamp))
                continue
            if not allowed(link): continue
            try: code,article,_,_=request(link,url)
            except (ValueError,requests.RequestException): continue
            if code!=200: continue
            root=BeautifulSoup(article,"html.parser",from_encoding="utf-8").select_one(".v_news_content,.wp_articlecontent")
            if root:
                tables={id(tr) for tr in root.select("tr")}
                paragraphs=[node.get_text(" ",strip=True) for node in root.select("tr,p") if node.name=="tr" or id(node.find_parent("tr")) not in tables]
                posts.append((title,"\n".join(paragraphs) or root.get_text("\n",strip=True),link,stamp))
        return posts,""
    if kind in ("rss","index"):
        with requests.get(url,timeout=(5,15),stream=True) as r:
            r.raise_for_status()
            buf=bytearray()
            for chunk in r.iter_content(65536):
                buf.extend(chunk)
                if len(buf)>12_000_000: raise ValueError("订阅超出大小限制")
        if not buf: raise ValueError("订阅为空")
        rows=read_feed(buf)
        if kind=="index":
            rows=[(title,body,article_url(link),stamp) for title,body,link,stamp in rows]
        return rows,""
    rows=[]
    if kind=="x":
        params={"query":os.getenv("SOLIS_X_QUERY",'(from:MLHacks OR from:Devpost OR student OR university OR undergraduate) (hackathon OR competition OR contest) -is:retweet'),
                "max_results":100,"tweet.fields":"created_at"}
        if cursor: params["since_id"]=cursor
        newest=cursor
        visited=set()
        while True:
            r=requests.get(url,headers={"Authorization":"Bearer "+os.environ["SOLIS_X_BEARER_TOKEN"]},params=params,timeout=15)
            r.raise_for_status()
            data=r.json()
            if data.get("errors") and not data.get("data"): raise ValueError("搜索接口未取得结果")
            for tweet in data.get("data",[]):
                text=tweet["text"]
                rows.append((text.splitlines()[0][:180],text,"https://x.com/i/web/status/"+tweet["id"],epoch(tweet.get("created_at"))))
                newest=str(max(int(newest or 0),int(tweet["id"])))
            token=data.get("meta",{}).get("next_token")
            if not token or not cursor: break
            if token in visited: raise ValueError("搜索分页未推进")
            visited.add(token)
            params["next_token"]=token
        return rows,newest
    position=0
    newest=cursor
    visited=set()
    while True:
        r=requests.get(url,params={"open_id":os.environ["SOLIS_DOUYIN_OPEN_ID"],"count":20,"cursor":position},
                       headers={"access-token":os.environ["SOLIS_DOUYIN_ACCESS_TOKEN"]},timeout=15)
        r.raise_for_status()
        data=r.json()["data"]
        if data.get("error_code"): raise ValueError("授权账号接口不可用")
        for video in data.get("list",[]):
            stamp=epoch(video.get("create_time"))
            rows.append((video.get("title",""),video.get("title",""),video.get("share_url",""),stamp))
            newest=str(max(int(newest or 0),stamp))
        next_cursor=data.get("cursor")
        if not data.get("has_more") or not cursor or any(0<t<=int(cursor) for _,_,_,t in rows): break
        if next_cursor is None or str(next_cursor)==str(position) or str(next_cursor) in visited:
            raise ValueError("授权账号分页未推进")
        visited.add(str(next_cursor))
        position=next_cursor
    return rows,newest


def poll(source,interval=300):
    key=source_id(source)
    now=int(time.time())
    with database() as db: old=db.execute("SELECT * FROM social_check WHERE source=?",(key,)).fetchone()
    if old and old["retry"]>now: return
    cursor=old["cursor"] if old else ""
    success=old["success"] if old else 0
    retry=now+interval
    scanned=matched=0
    try:
        try:
            posts,next_cursor=fetch(source,cursor)
        except requests.ConnectionError:
            time.sleep(1)
            posts,next_cursor=fetch(source,cursor)
        with database(True) as db:
            for title,body,url,published in posts:
                scanned+=1
                link=source_link(source[0],url)
                if not link or not title or not published or not now-90*86400<=published<=now+86400: continue
                result=classify(title,body)
                if not result:
                    db.execute("DELETE FROM social_post WHERE url=?",(link,))
                    continue
                name,cat,audience=result
                event_key=re.sub(r"[\W_]+","",name.casefold())
                end=registration_end(body)
                db.execute("""INSERT INTO social_post(url,event_key,platform,source,name,category,audience,excerpt,published,detected,end_day)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(url) DO UPDATE SET event_key=excluded.event_key,name=excluded.name,
                    category=excluded.category,audience=excluded.audience,excerpt=excluded.excerpt,published=excluded.published,end_day=excluded.end_day""",
                    (link,event_key,*source[:2],name,cat,audience,body[:500],published,now,end))
                if not end or end>=china_today(): matched+=1
        cursor=next_cursor
        status="已连接"
        success=now
    except (requests.RequestException,ValueError,KeyError,ET.ParseError) as exc:
        response=getattr(exc,"response",None)
        code=response.status_code if response is not None else 0
        status={401:"授权失效",403:"来源拒绝访问",429:"来源限流"}.get(code,"读取失败")
        if code in (401,403): retry=now+3600
        if code==429:
            delay=response.headers.get("Retry-After","")
            retry=max(retry,now+(int(delay) if delay.isdigit() else max(epoch(delay)-now,900)))
    with database(True) as db:
        db.execute("INSERT OR REPLACE INTO social_check VALUES(?,?,?,?,?,?,?,?)",(key,now,success,retry,status,scanned,matched,cursor))


def run():
    interval=max(60,int(os.getenv("SOLIS_DISCOVERY_SECONDS","300")))
    with ThreadPoolExecutor(max_workers=4) as pool:
        while True:
            try: list(pool.map(lambda source:poll(source,interval),sources()))
            except (OSError,ValueError,TypeError): pass
            time.sleep(15)


def china_today():
    return datetime.now(timezone(timedelta(hours=8))).date().isoformat()


def listing(platform="",category="",query="",limit=50):
    conditions=["published>=?","(end_day='' OR end_day>=?)"]
    args=[int(time.time())-90*86400,china_today()]
    for field,value in (("platform",platform),("category",category)):
        if value: conditions.append(field+"=?");args.append(value)
    if query: conditions.append("instr(lower(name||audience),lower(?))>0");args.append(query)
    with database() as db:
        rows=db.execute("SELECT * FROM social_post WHERE "+" AND ".join(conditions)+" ORDER BY detected DESC,published DESC,url",args)
        events={}
        for row in rows:
            key=row["event_key"]
            if key not in events:
                if len(events)>=limit: continue
                events[key]={k:row[k] for k in ("name","category","audience","detected","published","end_day")}
                events[key]["sources"]=[]
            events[key]["sources"].append({"platform":row["platform"],"name":row["source"],"url":row["url"]})
        statuses=[]
        try: configured=sources()
        except (OSError,ValueError,KeyError,TypeError): configured=[];statuses.append({"name":"订阅配置","status":"配置文件无法读取"})
        for source in configured:
            row=db.execute("SELECT checked,success,status,scanned,matched FROM social_check WHERE source=?",(source_id(source),)).fetchone()
            statuses.append({"platform":source[0],"name":source[1],**(dict(row) if row else {"status":"等待首次采集"})})
        for key,label in PLATFORMS.items():
            if not any(s[0]==key for s in configured): statuses.append({"platform":key,"name":label,"status":"待配置订阅或授权"})
            elif key in ("x","douyin") and not any(s[2]==key for s in configured):
                statuses.append({"platform":key,"name":label+"官方接口","status":"待授权"})
    return {"events":list(events.values()),"channels":statuses}
