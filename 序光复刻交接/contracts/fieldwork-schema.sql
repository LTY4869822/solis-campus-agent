PRAGMA foreign_keys=ON;
BEGIN;
CREATE TABLE account(id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, password TEXT NOT NULL);

CREATE TABLE agent_artifact(run INTEGER PRIMARY KEY REFERENCES agent_run,file TEXT REFERENCES asset);

CREATE TABLE agent_input_file(run INTEGER NOT NULL REFERENCES agent_run,file TEXT NOT NULL REFERENCES asset,mode TEXT NOT NULL,PRIMARY KEY(run,file));

CREATE TABLE agent_run(
            id INTEGER PRIMARY KEY, room TEXT NOT NULL REFERENCES workspace, author TEXT NOT NULL REFERENCES account,
            token TEXT NOT NULL, prompt TEXT NOT NULL, intent TEXT NOT NULL, file TEXT,
            status TEXT NOT NULL, created TEXT NOT NULL, result TEXT NOT NULL DEFAULT '',
            tasks TEXT NOT NULL DEFAULT '[]', trace TEXT NOT NULL DEFAULT '[]', engine TEXT NOT NULL DEFAULT '',
            decision TEXT NOT NULL DEFAULT '', thread INTEGER NOT NULL DEFAULT 0, UNIQUE(room,author,token));

CREATE TABLE agent_thread(id INTEGER PRIMARY KEY,room TEXT NOT NULL REFERENCES workspace,title TEXT NOT NULL,created TEXT NOT NULL, request_key TEXT);

CREATE TABLE agent_view(user TEXT REFERENCES account,room TEXT REFERENCES workspace,thread INTEGER NOT NULL,PRIMARY KEY(user,room));

CREATE TABLE asset(id TEXT PRIMARY KEY, workspace TEXT REFERENCES workspace, owner TEXT REFERENCES account, name TEXT, body BLOB NOT NULL);

CREATE TABLE bookmark(user TEXT REFERENCES account,event TEXT,PRIMARY KEY(user,event));

CREATE TABLE bulletin_check(url TEXT PRIMARY KEY,checked TEXT NOT NULL,success TEXT,health TEXT NOT NULL);

CREATE TABLE coverage_feed(event TEXT PRIMARY KEY,url TEXT NOT NULL,checked TEXT NOT NULL,success TEXT,health TEXT NOT NULL,item_count INTEGER NOT NULL DEFAULT 0);

CREATE TABLE coverage_story(event TEXT NOT NULL,url TEXT NOT NULL,publisher TEXT NOT NULL,title TEXT NOT NULL,published TEXT NOT NULL,found TEXT NOT NULL,PRIMARY KEY(event,url));

CREATE TABLE directory_check(event TEXT PRIMARY KEY,url TEXT NOT NULL,checked TEXT NOT NULL,success TEXT,health TEXT NOT NULL,item_count INTEGER NOT NULL DEFAULT 0);

CREATE TABLE directory_listing(event TEXT NOT NULL,url TEXT NOT NULL,title TEXT NOT NULL,organiser TEXT NOT NULL,starts TEXT NOT NULL,ends TEXT NOT NULL,found TEXT NOT NULL,changed TEXT NOT NULL,PRIMARY KEY(event,url));

CREATE TABLE entry(user TEXT REFERENCES account, event TEXT, personal TEXT REFERENCES workspace, team TEXT REFERENCES team, info TEXT NOT NULL, PRIMARY KEY(user,event));

CREATE TABLE event_deadline(event TEXT NOT NULL,kind TEXT NOT NULL,current TEXT NOT NULL,previous TEXT,verified TEXT NOT NULL,PRIMARY KEY(event,kind));

CREATE TABLE invitation(team TEXT REFERENCES team, recipient TEXT REFERENCES account,PRIMARY KEY(team,recipient));

CREATE TABLE monitor(url TEXT PRIMARY KEY, checked TEXT, success TEXT, health TEXT, etag TEXT, modified TEXT, digest TEXT, snapshot TEXT, dates TEXT);

CREATE TABLE news(id INTEGER PRIMARY KEY, source TEXT, url TEXT, title TEXT, kind TEXT, found TEXT, fingerprint TEXT, published TEXT, baseline INTEGER NOT NULL DEFAULT 1, UNIQUE(source,url,fingerprint));

CREATE TABLE note(id TEXT PRIMARY KEY,user TEXT REFERENCES account,event TEXT,info TEXT);

CREATE TABLE revision(id INTEGER PRIMARY KEY CHECK(id=1),n INTEGER NOT NULL);

CREATE TABLE seeker(id TEXT PRIMARY KEY,user TEXT REFERENCES account,event TEXT,info TEXT);

CREATE TABLE session(token TEXT PRIMARY KEY, user TEXT REFERENCES account, expires INTEGER);

CREATE TABLE team(id TEXT PRIMARY KEY REFERENCES workspace, event TEXT NOT NULL, owner TEXT REFERENCES account, info TEXT NOT NULL, capacity INTEGER);

CREATE TABLE workspace(id TEXT PRIMARY KEY, event TEXT NOT NULL, data TEXT NOT NULL);

CREATE INDEX agent_room_history ON agent_run(room,id DESC);

CREATE UNIQUE INDEX agent_thread_busy ON agent_run(room,thread) WHERE status IN ('queued','running');

CREATE INDEX news_by_source ON news(source,id DESC);

CREATE INDEX team_members ON entry(team);

CREATE UNIQUE INDEX thread_creation_key ON agent_thread(room,request_key);

CREATE INDEX thread_runs ON agent_run(room,thread,id DESC);

CREATE INDEX threads_by_room ON agent_thread(room,id DESC);
INSERT INTO revision(id,n) VALUES(1,0);
COMMIT;
