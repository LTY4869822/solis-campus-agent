"""Keep the official deadline and its preceding revision for each event and track."""

import json
from datetime import datetime, timedelta, timezone


def scoped_dates(dates, event):
    return dates.get("tracks", {}).get(event["id"], {}) if "tracks" in dates else dates


def source_fresh(health, success):
    if not success or health not in ("已同步", "仅页面变更"):
        return False
    try:
        stamp = datetime.fromisoformat(success)
    except (TypeError, ValueError):
        return False
    return bool(
        stamp.tzinfo and datetime.now(timezone.utc) - stamp <= timedelta(days=1)
    )


def deadline_keys(event):
    return (
        "registration",
        "delivery",
        *("registration-" + group for group in event.get("registrationGroups", {})),
    )


def observed_deadline(event, dates, kind):
    label = dates.get("scopeLabel", "")
    if kind.startswith("registration-"):
        group = kind.removeprefix("registration-")
        dates = dates.get("groups", {}).get(group, {})
        label = event["registrationGroups"][group]
        kind = "registration"
    day = dates.get("end" if kind == "registration" else "delivery")
    if not day:
        return None
    instant = (
        dates.get("endTime", "")
        if kind == "registration" or dates.get("end") == day
        else ""
    )
    return {
        "day": day,
        "instant": instant,
        "url": dates.get("url") or event["url"],
        "scope": dates.get("scope") or event["name"],
        "evidence": dates.get("evidence", ""),
        "label": label,
        "edition": dates.get("edition", ""),
        "open": dates.get("open", "") if kind == "registration" else "",
    }


def record_deadlines(db, event, dates, verified):
    if not verified:
        return
    dates = scoped_dates(dates, event)
    for kind in deadline_keys(event):
        current = observed_deadline(event, dates, kind)
        if not current:
            continue
        row = db.execute(
            "SELECT * FROM event_deadline WHERE event=? AND kind=?", (event["id"], kind)
        ).fetchone()
        before = json.loads(row["current"]) if row else None
        if row and verified < row["verified"]:
            continue
        previous = row["previous"] if row else None
        if (
            before
            and current["edition"]
            and before.get("edition") != current["edition"]
        ):
            previous = None
        elif before and (before["day"], before["instant"]) != (
            current["day"],
            current["instant"],
        ):
            previous = json.dumps(
                dict(before, verified=row["verified"]), ensure_ascii=False
            )
        db.execute(
            "INSERT OR REPLACE INTO event_deadline VALUES(?,?,?,?,?)",
            (
                event["id"],
                kind,
                json.dumps(current, ensure_ascii=False),
                previous,
                verified,
            ),
        )


def deadline_view(event, dates, kind, monitor, row):
    current = observed_deadline(event, dates, kind)
    if not current and not row:
        return None
    if (
        not current
        and dates.get("edition")
        and json.loads(row["current"]).get("edition") != dates["edition"]
    ):
        return None
    confirmed = bool(
        current and monitor and source_fresh(monitor["health"], monitor["success"])
    )
    return dict(
        current or json.loads(row["current"]),
        confirmed=confirmed,
        verified=monitor["success"] if current and monitor else row["verified"],
        previous=json.loads(row["previous"]) if row and row["previous"] else None,
    )
