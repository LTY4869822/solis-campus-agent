"""Filter the full catalog before limiting a page of results."""
from datetime import date, datetime, timezone


def select(events, today, query="", ids=None, status="all", group="", after="", before=""):
    for day in (after,before):
        if day:
            date.fromisoformat(day)
    if before and after and before < after:
        raise ValueError("截止区间结束日早于开始日")
    counts={"upcoming":0,"open":0,"closed":0,"unknown":0}
    matches=[]
    for event in events:
        if ids is not None and event["id"] not in ids:
            continue
        if query.strip().casefold() not in " ".join(str(event.get(k) or "") for k in ("id","name","alias","cat","type")).casefold():
            continue
        ds=[d for k,d in (event.get("deadlines") or {}).items() if k.startswith("registration") and d and
            (not group or group in (d.get("label") or "") or group in (d.get("scope") or ""))]
        if group and not ds:
            continue
        confirmed=[d for d in ds if d.get("confirmed") and d.get("day")]
        def future(d):
            if d.get("instant"):
                return datetime.fromisoformat(d["instant"]).timestamp()>datetime.now(timezone.utc).timestamp()
            return d["day"]>=today
        upcoming=[d for d in confirmed if future(d)]
        opened=[d for d in upcoming if d.get("open") and d["open"]<=today]
        past=[d for d in confirmed if not future(d)]
        states={"upcoming":upcoming,"open":opened,"closed":past if not upcoming else [],"unknown":[]}
        unknown=not confirmed
        for key in counts:
            present=unknown if key=="unknown" else bool(states[key])
            if present:
                counts[key]+=1
        if status=="unknown" and not unknown or status not in ("all","unknown") and not states[status]:
            continue
        pool=confirmed if status in ("all","unknown") else states[status]
        in_range=[d for d in pool if (not after or d["day"]>=after) and (not before or d["day"]<=before)]
        if (after or before) and not in_range:
            continue
        sort_day=min((d["day"] for d in (in_range if (after or before or status!="all") else upcoming)),default="9999")
        if group or after or before or status!="all":
            visible=in_range if (after or before or status not in ("all","unknown")) else ds
            event={**event,"deadlines":{k:d for k,d in (event.get("deadlines") or {}).items()
                                         if k.startswith("registration") and d in visible}}
        matches.append((sort_day,event))
    matches.sort(key=lambda pair:pair[0])
    return [e for _,e in matches],counts
