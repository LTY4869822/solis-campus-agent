"""Back up Fieldwork's live SQLite database or restore a checked snapshot to a new directory."""

import argparse
import hashlib
import json
import shutil
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


DATABASE = "fieldwork.sqlite3"


def read_database(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)


def verify(path):
    with closing(read_database(path)) as db:
        required = {
            "account",
            "entry",
            "workspace",
            "team",
            "asset",
            "note",
            "agent_run",
        }
        tables = {
            r[0]
            for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if not required <= tables:
            raise ValueError("数据库缺少竞野业务表")
        if (
            db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
            or db.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise ValueError("数据库完整性检查失败")


def checksum(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def transfer(action, source, target):
    source, target = Path(source).resolve(), Path(target).resolve()
    original = source / DATABASE
    if not original.is_file():
        raise ValueError("来源目录中找不到竞野数据库")
    if action not in ("backup", "restore"):
        raise ValueError("操作应为 backup 或 restore")
    manifest = None
    if action == "restore":
        manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
        if (
            not isinstance(manifest, dict)
            or manifest.get("format") != "fieldwork-sqlite-v1"
        ):
            raise ValueError("备份清单格式不正确")
    # Reserve the destination exclusively, including when two operators choose the same path.
    target.mkdir(mode=0o700, parents=True, exist_ok=False)
    try:
        with tempfile.TemporaryDirectory(dir=target) as staging:
            path = Path(staging) / DATABASE
            if action == "backup":
                with (
                    closing(read_database(original)) as src,
                    closing(sqlite3.connect(path)) as dst,
                ):
                    src.backup(dst, pages=256, sleep=0.05)
                    dst.execute("PRAGMA journal_mode=DELETE").fetchone()
            else:
                shutil.copyfile(original, path)
            value = checksum(path)
            if manifest and value != manifest.get("sha256"):
                raise ValueError("备份文件校验值不匹配")
            verify(path)
            if action == "backup":
                meta = {
                    "format": "fieldwork-sqlite-v1",
                    "created": datetime.now(timezone.utc).isoformat(),
                    "sha256": value,
                    "bytes": path.stat().st_size,
                }
                (target / "manifest.json").write_text(
                    json.dumps(meta, indent=2) + "\n", encoding="utf-8"
                )
            path.rename(target / DATABASE)
        return value
    except Exception:
        # An unsuccessful snapshot has no usable database or valid manifest.
        if not (target / DATABASE).exists():
            if action == "backup":
                (target / "manifest.json").unlink(missing_ok=True)
            if not any(target.iterdir()):
                target.rmdir()
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("backup", "restore"))
    parser.add_argument(
        "--source", type=Path, required=True, help="现有数据目录或备份目录"
    )
    parser.add_argument("--to", type=Path, required=True, help="新建的目标目录")
    args = parser.parse_args()
    try:
        value = transfer(args.action, args.source, args.to)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"操作失败 · {exc}\n")
    print(f"{args.to.resolve()} · SHA-256 {value}")
