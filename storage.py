"""Persistent Fieldwork data; the database lives outside the public web root."""

import json
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("FIELDWORK_DATA", Path.home() / ".fieldwork"))
DATA.mkdir(parents=True, exist_ok=True)
CATALOG = json.loads((ROOT / "data/catalog.json").read_text(encoding="utf-8"))
BY_ID = {e["id"]: e for e in CATALOG}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connection(write=False):
    db = sqlite3.connect(DATA / "fieldwork.sqlite3", timeout=20, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def setup():
    with closing(sqlite3.connect(DATA / "fieldwork.sqlite3")) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript("""
        CREATE TABLE IF NOT EXISTS revision(id INTEGER PRIMARY KEY CHECK(id=1),n INTEGER NOT NULL);
        INSERT OR IGNORE INTO revision VALUES(1,0);
        CREATE TABLE IF NOT EXISTS account(id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, password TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS session(token TEXT PRIMARY KEY, user TEXT REFERENCES account, expires INTEGER);
        CREATE TABLE IF NOT EXISTS workspace(id TEXT PRIMARY KEY, event TEXT NOT NULL, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS team(id TEXT PRIMARY KEY REFERENCES workspace, event TEXT NOT NULL, owner TEXT REFERENCES account, info TEXT NOT NULL, capacity INTEGER);
        CREATE TABLE IF NOT EXISTS entry(user TEXT REFERENCES account, event TEXT, personal TEXT REFERENCES workspace, team TEXT REFERENCES team, info TEXT NOT NULL, PRIMARY KEY(user,event));
        CREATE INDEX IF NOT EXISTS team_members ON entry(team);
        CREATE TABLE IF NOT EXISTS bookmark(user TEXT REFERENCES account,event TEXT,PRIMARY KEY(user,event));
        CREATE TABLE IF NOT EXISTS note(id TEXT PRIMARY KEY,user TEXT REFERENCES account,event TEXT,info TEXT);
        CREATE TABLE IF NOT EXISTS seeker(id TEXT PRIMARY KEY,user TEXT REFERENCES account,event TEXT,info TEXT);
        CREATE TABLE IF NOT EXISTS invitation(team TEXT REFERENCES team, recipient TEXT REFERENCES account,PRIMARY KEY(team,recipient));
        CREATE TABLE IF NOT EXISTS asset(id TEXT PRIMARY KEY, workspace TEXT REFERENCES workspace, owner TEXT REFERENCES account, name TEXT, body BLOB NOT NULL);
        CREATE TABLE IF NOT EXISTS agent_run(
            id INTEGER PRIMARY KEY, room TEXT NOT NULL REFERENCES workspace, author TEXT NOT NULL REFERENCES account,
            token TEXT NOT NULL, prompt TEXT NOT NULL, intent TEXT NOT NULL, file TEXT,
            status TEXT NOT NULL, created TEXT NOT NULL, result TEXT NOT NULL DEFAULT '',
            tasks TEXT NOT NULL DEFAULT '[]', trace TEXT NOT NULL DEFAULT '[]', engine TEXT NOT NULL DEFAULT '',
            decision TEXT NOT NULL DEFAULT '', UNIQUE(room,author,token));
        CREATE INDEX IF NOT EXISTS agent_room_history ON agent_run(room,id DESC);
        CREATE TABLE IF NOT EXISTS agent_artifact(run INTEGER PRIMARY KEY REFERENCES agent_run,file TEXT REFERENCES asset);
        CREATE TABLE IF NOT EXISTS agent_input_file(run INTEGER NOT NULL REFERENCES agent_run,file TEXT NOT NULL REFERENCES asset,mode TEXT NOT NULL,PRIMARY KEY(run,file));
        CREATE TABLE IF NOT EXISTS agent_thread(id INTEGER PRIMARY KEY,room TEXT NOT NULL REFERENCES workspace,title TEXT NOT NULL,created TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS threads_by_room ON agent_thread(room,id DESC);
        CREATE TABLE IF NOT EXISTS agent_view(user TEXT REFERENCES account,room TEXT REFERENCES workspace,thread INTEGER NOT NULL,PRIMARY KEY(user,room));
        CREATE TABLE IF NOT EXISTS monitor(url TEXT PRIMARY KEY, checked TEXT, success TEXT, health TEXT, etag TEXT, modified TEXT, digest TEXT, snapshot TEXT, dates TEXT);
        CREATE TABLE IF NOT EXISTS event_deadline(event TEXT NOT NULL,kind TEXT NOT NULL,current TEXT NOT NULL,previous TEXT,verified TEXT NOT NULL,PRIMARY KEY(event,kind));
        CREATE TABLE IF NOT EXISTS news(id INTEGER PRIMARY KEY, source TEXT, url TEXT, title TEXT, kind TEXT, found TEXT, fingerprint TEXT, published TEXT, UNIQUE(source,url,fingerprint));
        CREATE INDEX IF NOT EXISTS news_by_source ON news(source,id DESC);
        CREATE TABLE IF NOT EXISTS coverage_feed(event TEXT PRIMARY KEY,url TEXT NOT NULL,checked TEXT NOT NULL,success TEXT,health TEXT NOT NULL,item_count INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS coverage_story(event TEXT NOT NULL,url TEXT NOT NULL,publisher TEXT NOT NULL,title TEXT NOT NULL,published TEXT NOT NULL,found TEXT NOT NULL,PRIMARY KEY(event,url));
        CREATE TABLE IF NOT EXISTS directory_check(event TEXT PRIMARY KEY,url TEXT NOT NULL,checked TEXT NOT NULL,success TEXT,health TEXT NOT NULL,item_count INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS directory_listing(event TEXT NOT NULL,url TEXT NOT NULL,title TEXT NOT NULL,organiser TEXT NOT NULL,starts TEXT NOT NULL,ends TEXT NOT NULL,found TEXT NOT NULL,changed TEXT NOT NULL,PRIMARY KEY(event,url));
        CREATE TABLE IF NOT EXISTS bulletin_check(url TEXT PRIMARY KEY,checked TEXT NOT NULL,success TEXT,health TEXT NOT NULL);
        """)
        if "thread" not in {r[1] for r in db.execute("PRAGMA table_info(agent_run)")}:
            db.execute(
                "ALTER TABLE agent_run ADD COLUMN thread INTEGER NOT NULL DEFAULT 0"
            )
        if "request_key" not in {
            r[1] for r in db.execute("PRAGMA table_info(agent_thread)")
        }:
            db.execute("ALTER TABLE agent_thread ADD COLUMN request_key TEXT")
        db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS thread_creation_key ON agent_thread(room,request_key)"
        )
        db.execute("DROP INDEX IF EXISTS agent_room_busy")
        # Older runs only identify the exact version of an explicitly attached file.
        db.execute("""
            INSERT OR IGNORE INTO agent_input_file(run,file,mode)
            SELECT r.id,r.file,CASE step.value->>'tool' WHEN '读取资料' THEN 'read' ELSE 'metadata' END
            FROM agent_run r JOIN asset a ON a.id=r.file AND a.workspace=r.room, json_each(r.trace) step
            WHERE step.value->>'tool' IN ('读取资料','引用文件')
            AND NOT EXISTS (SELECT 1 FROM agent_input_file i WHERE i.run=r.id AND i.file=r.file)
        """)
        db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS agent_thread_busy ON agent_run(room,thread) WHERE status IN ('queued','running')"
        )
        db.execute(
            "CREATE INDEX IF NOT EXISTS thread_runs ON agent_run(room,thread,id DESC)"
        )
        if "baseline" not in {r[1] for r in db.execute("PRAGMA table_info(news)")}:
            db.execute(
                "ALTER TABLE news ADD COLUMN baseline INTEGER NOT NULL DEFAULT 1"
            )
