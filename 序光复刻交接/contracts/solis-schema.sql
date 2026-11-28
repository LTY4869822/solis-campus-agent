PRAGMA foreign_keys=ON;
BEGIN;
CREATE TABLE artifact (
          id INTEGER PRIMARY KEY, run TEXT NOT NULL REFERENCES run(id),
          name TEXT NOT NULL, content TEXT NOT NULL, body BLOB, UNIQUE(run,name)
        );

CREATE TABLE artifact_version (
          id INTEGER PRIMARY KEY, artifact INTEGER NOT NULL REFERENCES artifact(id),
          previous INTEGER REFERENCES artifact_version(id), content TEXT NOT NULL,
          baseline INTEGER NOT NULL DEFAULT 0, created INTEGER NOT NULL DEFAULT (unixepoch())
        );

CREATE TABLE deadline_fact (
          run TEXT NOT NULL REFERENCES run(id), event TEXT NOT NULL, kind TEXT NOT NULL,
          name TEXT NOT NULL, record TEXT NOT NULL, PRIMARY KEY(run,event,kind)
        );

CREATE TABLE event (
          id INTEGER PRIMARY KEY, run TEXT NOT NULL REFERENCES run(id), label TEXT NOT NULL
        );

CREATE TABLE joined_event (
          run TEXT NOT NULL REFERENCES run(id), event TEXT NOT NULL, name TEXT NOT NULL,
          PRIMARY KEY(run,event)
        );

CREATE TABLE model_config (
          owner TEXT PRIMARY KEY, provider TEXT NOT NULL, endpoint TEXT NOT NULL, model TEXT NOT NULL
        );

CREATE TABLE panel_source (
          id INTEGER PRIMARY KEY, owner TEXT NOT NULL, chat TEXT NOT NULL,
          kind TEXT NOT NULL, locator TEXT NOT NULL, name TEXT NOT NULL, excerpt TEXT NOT NULL DEFAULT '',
          UNIQUE(owner,chat,kind,locator)
        );

CREATE TABLE project_material (
          id INTEGER PRIMARY KEY, owner TEXT NOT NULL, project TEXT NOT NULL,
          kind TEXT NOT NULL, origin INTEGER NOT NULL, name TEXT NOT NULL, content TEXT NOT NULL,
          UNIQUE(owner,project,kind,origin)
        );

CREATE TABLE run (
          id TEXT PRIMARY KEY, owner TEXT NOT NULL, chat TEXT NOT NULL,
          status TEXT NOT NULL, input TEXT NOT NULL, reply TEXT NOT NULL DEFAULT '',
          created INTEGER NOT NULL DEFAULT (unixepoch())
        );

CREATE TABLE run_step (
          run TEXT NOT NULL REFERENCES run(id), item TEXT NOT NULL, kind TEXT NOT NULL,
          label TEXT NOT NULL, state TEXT NOT NULL,
          started INTEGER NOT NULL DEFAULT (unixepoch()), ended INTEGER,
          PRIMARY KEY(run,item)
        );

CREATE TABLE social_check (
          source TEXT PRIMARY KEY, checked INTEGER NOT NULL, success INTEGER NOT NULL, retry INTEGER NOT NULL,
          status TEXT NOT NULL, scanned INTEGER NOT NULL, matched INTEGER NOT NULL, cursor TEXT NOT NULL
        );

CREATE TABLE social_post (
          url TEXT PRIMARY KEY, event_key TEXT NOT NULL, platform TEXT NOT NULL, source TEXT NOT NULL,
          name TEXT NOT NULL, category TEXT NOT NULL, audience TEXT NOT NULL, excerpt TEXT NOT NULL,
          published INTEGER NOT NULL, detected INTEGER NOT NULL, end_day TEXT NOT NULL DEFAULT ''
        );

CREATE TABLE source_read (
          run TEXT NOT NULL REFERENCES run(id), source INTEGER NOT NULL REFERENCES panel_source(id),
          PRIMARY KEY(run,source)
        );

CREATE TABLE student_memory (
          id INTEGER PRIMARY KEY, owner TEXT NOT NULL, text TEXT NOT NULL,
          run TEXT NOT NULL REFERENCES run(id), UNIQUE(owner,text)
        );

CREATE TABLE "task" (
                id INTEGER PRIMARY KEY, run TEXT NOT NULL REFERENCES run(id),domain TEXT NOT NULL,
                title TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0, project_key TEXT NOT NULL DEFAULT '',
                event_id TEXT NOT NULL DEFAULT '',due_at TEXT NOT NULL DEFAULT '',remind_at TEXT NOT NULL DEFAULT '',
                dismissed INTEGER NOT NULL DEFAULT 0, UNIQUE(run,domain,project_key,event_id,title));

CREATE TABLE task_receipt (run TEXT NOT NULL REFERENCES run(id),task INTEGER NOT NULL,PRIMARY KEY(run,task));

CREATE TABLE web_result (
          run TEXT NOT NULL REFERENCES run(id), ref TEXT NOT NULL,
          url TEXT NOT NULL, title TEXT NOT NULL, snippet TEXT NOT NULL,
          opened INTEGER NOT NULL, PRIMARY KEY(run,ref)
        );

CREATE INDEX artifact_version_file ON artifact_version(artifact,id);

CREATE INDEX run_scope ON run(owner,chat,created);

CREATE INDEX social_event ON social_post(event_key,detected);
COMMIT;
