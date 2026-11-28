"""Review immutable versions and resolve the inputs of an archived Agent answer."""

import difflib
import hashlib
import re
from itertools import islice
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from werkzeug.exceptions import BadRequest, NotFound

from workspace_files import TEXT, text_body


def source_url(raw):
    try:
        parts = urlsplit(raw)
        host = parts.hostname
        port = parts.port
        if (
            not host
            or parts.scheme not in ("http", "https")
            or parts.username is not None
            or re.search(r"[\s\\\x00-\x1f\x7f]", raw)
        ):
            raise ValueError
        canonical_host = f"[{host}]" if ":" in host else host.encode("idna").decode()
        if port is not None and port != {"http": 80, "https": 443}[parts.scheme]:
            canonical_host += f":{port}"
        return urlunsplit(
            (
                parts.scheme,
                canonical_host,
                parts.path or "/",
                parts.query,
                parts.fragment,
            )
        )
    except (UnicodeError, ValueError):
        raise BadRequest("请输入可在浏览器打开的完整 HTTP 或 HTTPS 网址。")


def thread_inputs(db, room, thread):
    return [
        dict(row)
        for row in db.execute(
            """
        SELECT i.file, max(i.mode='read') AS wasRead, max(r.id) AS lastRun
        FROM agent_input_file i JOIN agent_run r ON r.id=i.run
        WHERE r.room=? AND r.thread=? GROUP BY i.file ORDER BY lastRun DESC,i.file
    """,
            (room, thread),
        )
    ]


def byte_diff(name, before, after):
    if before == after:
        return {"mode": "identical"}
    if Path(name).suffix.lower() not in TEXT | {".html", ".htm"}:
        return {"mode": "binary"}
    if max(len(before), len(after)) > 160_000:
        return {"mode": "large"}
    old, new = (text_body(raw).splitlines() for raw in (before, after))
    if max(len(old), len(new)) > 2000:
        return {"mode": "large"}
    if old == new:
        return {"mode": "encoding"}
    patch = difflib.unified_diff(old, new, n=3, lineterm="")
    # The file and version labels appear in the inspector header.
    rows = list(islice(patch, 2, 203))
    return {
        "mode": "text",
        "lines": [line[:600] + ("…" if len(line) > 600 else "") for line in rows[:200]],
        "truncated": len(rows) > 200,
    }


def version_review(db, room, files, fid):
    index = next((i for i, row in enumerate(files) if row["id"] == fid), None)
    if index is None:
        raise NotFound("此项目中找不到该文件版本")
    current = files[index]
    previous = next(
        (f for f in reversed(files[:index]) if f["name"] == current["name"]), None
    )

    def load_version(meta):
        row = db.execute(
            "SELECT body FROM asset WHERE id=? AND workspace=?", (meta["id"], room)
        ).fetchone()
        if not row:
            raise NotFound("该版本的原始文件不可用")
        raw = row["body"]
        return dict(meta, size=len(raw), sha256=hashlib.sha256(raw).hexdigest()), raw

    latest, body = load_version(current)
    base, old_body = load_version(previous) if previous else (None, b"")
    run = db.execute(
        """
        SELECT r.id,r.prompt,r.result,r.thread,r.created FROM agent_artifact a JOIN agent_run r ON a.run=r.id
        WHERE a.file=? AND r.room=?
    """,
        (fid, room),
    ).fetchone()
    origin = None
    if run:
        inputs = [
            dict(r)
            for r in db.execute(
                """
            SELECT i.file,i.mode FROM agent_input_file i JOIN asset a ON a.id=i.file
            WHERE i.run=? AND a.workspace=?
        """,
                (run["id"], room),
            )
        ]
        origin = dict(run, inputs=inputs)
    return dict(
        current=latest,
        previous=base,
        diff=byte_diff(current["name"], old_body, body),
        origin=origin,
    )
