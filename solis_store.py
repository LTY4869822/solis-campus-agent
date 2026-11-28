"""Durable, browser-scoped task runs for the local Solis workspace."""

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path


DATA = Path(os.environ.get("SOLIS_DATA", Path.home() / ".solis")).resolve()
DOMAINS = ("study", "contest", "career")


@contextmanager
def database(write=False):
    DATA.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DATA / "studio.sqlite3", timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    finally:
        db.close()


def setup():
    with database() as db:
        db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS model_config (
          owner TEXT PRIMARY KEY, provider TEXT NOT NULL, endpoint TEXT NOT NULL, model TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS run (
          id TEXT PRIMARY KEY, owner TEXT NOT NULL, chat TEXT NOT NULL,
          status TEXT NOT NULL, input TEXT NOT NULL, reply TEXT NOT NULL DEFAULT '',
          created INTEGER NOT NULL DEFAULT (unixepoch())
        );
        CREATE INDEX IF NOT EXISTS run_scope ON run(owner,chat,created);
        CREATE TABLE IF NOT EXISTS student_memory (
          id INTEGER PRIMARY KEY, owner TEXT NOT NULL, text TEXT NOT NULL,
          run TEXT NOT NULL REFERENCES run(id), UNIQUE(owner,text)
        );
        CREATE TABLE IF NOT EXISTS event (
          id INTEGER PRIMARY KEY, run TEXT NOT NULL REFERENCES run(id), label TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS artifact (
          id INTEGER PRIMARY KEY, run TEXT NOT NULL REFERENCES run(id),
          name TEXT NOT NULL, content TEXT NOT NULL, UNIQUE(run,name)
        );
        CREATE TABLE IF NOT EXISTS task (
          id INTEGER PRIMARY KEY, run TEXT NOT NULL REFERENCES run(id),
          domain TEXT NOT NULL, title TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0,
          UNIQUE(run,domain,title)
        );
        CREATE TABLE IF NOT EXISTS artifact_version (
          id INTEGER PRIMARY KEY, artifact INTEGER NOT NULL REFERENCES artifact(id),
          previous INTEGER REFERENCES artifact_version(id), content TEXT NOT NULL,
          baseline INTEGER NOT NULL DEFAULT 0, created INTEGER NOT NULL DEFAULT (unixepoch())
        );
        CREATE INDEX IF NOT EXISTS artifact_version_file ON artifact_version(artifact,id);
        CREATE TABLE IF NOT EXISTS panel_source (
          id INTEGER PRIMARY KEY, owner TEXT NOT NULL, chat TEXT NOT NULL,
          kind TEXT NOT NULL, locator TEXT NOT NULL, name TEXT NOT NULL, excerpt TEXT NOT NULL DEFAULT '',
          UNIQUE(owner,chat,kind,locator)
        );
        CREATE TABLE IF NOT EXISTS source_read (
          run TEXT NOT NULL REFERENCES run(id), source INTEGER NOT NULL REFERENCES panel_source(id),
          PRIMARY KEY(run,source)
        );
        CREATE TABLE IF NOT EXISTS run_step (
          run TEXT NOT NULL REFERENCES run(id), item TEXT NOT NULL, kind TEXT NOT NULL,
          label TEXT NOT NULL, state TEXT NOT NULL,
          started INTEGER NOT NULL DEFAULT (unixepoch()), ended INTEGER,
          PRIMARY KEY(run,item)
        );
        CREATE TABLE IF NOT EXISTS web_result (
          run TEXT NOT NULL REFERENCES run(id), ref TEXT NOT NULL,
          url TEXT NOT NULL, title TEXT NOT NULL, snippet TEXT NOT NULL,
          opened INTEGER NOT NULL, PRIMARY KEY(run,ref)
        );
        CREATE TABLE IF NOT EXISTS deadline_fact (
          run TEXT NOT NULL REFERENCES run(id), event TEXT NOT NULL, kind TEXT NOT NULL,
          name TEXT NOT NULL, record TEXT NOT NULL, PRIMARY KEY(run,event,kind)
        );
        CREATE TABLE IF NOT EXISTS project_material (
          id INTEGER PRIMARY KEY, owner TEXT NOT NULL, project TEXT NOT NULL,
          kind TEXT NOT NULL, origin INTEGER NOT NULL, name TEXT NOT NULL, content TEXT NOT NULL,
          UNIQUE(owner,project,kind,origin)
        );
        CREATE TABLE IF NOT EXISTS joined_event (
          run TEXT NOT NULL REFERENCES run(id), event TEXT NOT NULL, name TEXT NOT NULL,
          PRIMARY KEY(run,event)
        );
        CREATE TABLE IF NOT EXISTS task_receipt (run TEXT NOT NULL REFERENCES run(id),task INTEGER NOT NULL,PRIMARY KEY(run,task));
        CREATE TABLE IF NOT EXISTS social_post (
          url TEXT PRIMARY KEY, event_key TEXT NOT NULL, platform TEXT NOT NULL, source TEXT NOT NULL,
          name TEXT NOT NULL, category TEXT NOT NULL, audience TEXT NOT NULL, excerpt TEXT NOT NULL,
          published INTEGER NOT NULL, detected INTEGER NOT NULL, end_day TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS social_event ON social_post(event_key,detected);
        CREATE TABLE IF NOT EXISTS social_check (
          source TEXT PRIMARY KEY, checked INTEGER NOT NULL, success INTEGER NOT NULL, retry INTEGER NOT NULL,
          status TEXT NOT NULL, scanned INTEGER NOT NULL, matched INTEGER NOT NULL, cursor TEXT NOT NULL
        );
        """)
        db.execute("BEGIN IMMEDIATE")
        if "end_day" not in {r["name"] for r in db.execute("PRAGMA table_info(social_post)")}:
            db.execute("ALTER TABLE social_post ADD COLUMN end_day TEXT NOT NULL DEFAULT ''")
        if "project_key" not in {r["name"] for r in db.execute("PRAGMA table_info(task)")}:
            db.execute("""CREATE TABLE task_scoped (
                id INTEGER PRIMARY KEY, run TEXT NOT NULL REFERENCES run(id),domain TEXT NOT NULL,
                title TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0, project_key TEXT NOT NULL DEFAULT '',
                event_id TEXT NOT NULL DEFAULT '',due_at TEXT NOT NULL DEFAULT '',remind_at TEXT NOT NULL DEFAULT '',
                dismissed INTEGER NOT NULL DEFAULT 0, UNIQUE(run,domain,project_key,event_id,title))""")
            db.execute("""INSERT INTO task_scoped(id,run,domain,title,done,project_key)
                SELECT t.id,t.run,t.domain,t.title,t.done,coalesce(json_extract(r.input,'$.context.projectId'),
                json_extract(r.input,'$.context.project'),'') FROM task t JOIN run r ON r.id=t.run""")
            db.execute("DROP TABLE task")
            db.execute("ALTER TABLE task_scoped RENAME TO task")
        if "body" not in {r["name"] for r in db.execute("PRAGMA table_info(artifact)")}:
            db.execute("ALTER TABLE artifact ADD COLUMN body BLOB")
        db.execute("""INSERT INTO artifact_version(artifact,content,baseline,created)
            SELECT a.id,a.content,1,r.created FROM artifact a JOIN run r ON r.id=a.run
            WHERE NOT EXISTS (SELECT 1 FROM artifact_version v WHERE v.artifact=a.id)
            ORDER BY r.created,a.id""")
        db.execute("""INSERT OR IGNORE INTO panel_source(owner,chat,kind,locator,name)
            SELECT owner,chat,'upload',id,json_extract(input,'$.attachment.name') FROM run
            WHERE json_type(input,'$.attachment.name')='text' ORDER BY rowid""")


def encode(value):
    return json.dumps(value, ensure_ascii=False)


def register_source(db, row, kind, locator, name, excerpt=""):
    scope = (row["owner"], row["chat"], kind, str(locator))
    db.execute("""INSERT OR IGNORE INTO panel_source(owner,chat,kind,locator,name,excerpt)
        VALUES(?,?,?,?,?,?)""", (*scope, name, excerpt))
    return db.execute("""SELECT id FROM panel_source WHERE owner=? AND chat=?
        AND kind=? AND locator=?""", scope).fetchone()[0]
