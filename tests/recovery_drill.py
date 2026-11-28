"""Back up an active isolated Fieldwork instance and re-open its work in a fresh service."""

import base64
import hashlib
import io
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path

import requests
from pypdf import PdfWriter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.fieldwork_data import transfer


@contextmanager
def service(data):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    process = subprocess.Popen(
        [
            sys.executable,
            "-X",
            "utf8",
            "server.py",
            "--no-monitor",
            "--port",
            str(port),
        ],
        cwd=ROOT,
        env={**os.environ, "FIELDWORK_DATA": str(data)},
        stdout=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and process.poll() is None:
            try:
                if requests.get(url + "/api/state", timeout=1).ok:
                    break
            except requests.ConnectionError:
                pass
            time.sleep(0.1)
        else:
            raise RuntimeError("隔离测试服务启动失败")
        yield url
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=15)


def student(url, name, mode):
    session = requests.Session()
    session.post(
        url + "/api/auth/" + mode,
        json={"name": name, "password": "isolated-student-password"},
        timeout=10,
    ).raise_for_status()
    return session


def cmd(session, url, op, **data):
    r = session.post(
        url + "/api/command", json={"event": "ugnas", "op": op, **data}, timeout=10
    )
    r.raise_for_status()
    return r.json()


def project(session, url):
    r = session.get(url + "/api/state", timeout=10)
    r.raise_for_status()
    return r.json()["state"]["projects"]["ugnas"]


def run():
    proof_buffer = io.BytesIO()
    pdf = PdfWriter()
    pdf.add_blank_page(width=72, height=72)
    pdf.write(proof_buffer)
    proof = proof_buffer.getvalue()
    original_bytes = b"first student draft"
    final_bytes = b"reviewed team submission"
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        active, archive, restored = (
            root / name for name in ("active", "snapshot", "restored")
        )
        with service(active) as url:
            alice = student(url, "发起人", "register")
            bob = student(url, "队友", "register")
            cmd(
                alice,
                url,
                "create-team",
                title="试用队",
                role="设计",
                when="周六",
                note="提交作品",
                max=2,
            )
            room = project(alice, url)["room"]
            cmd(bob, url, "join", team=room)
            cmd(alice, url, "work", title="恢复演练作品", contribution="资料整理")
            cmd(bob, url, "chat", room=room, text="请核对定稿")
            old = cmd(
                alice,
                url,
                "file",
                room=room,
                name="作品.txt",
                chat=True,
                base64=base64.b64encode(original_bytes).decode(),
            )["file"]
            new = cmd(
                bob,
                url,
                "file",
                room=room,
                name="作品.txt",
                base64=base64.b64encode(final_bytes).decode(),
            )["file"]
            cmd(alice, url, "final", room=room, id=new)
            cmd(
                alice,
                url,
                "award",
                title="校级一等奖",
                name="证书.pdf",
                base64=base64.b64encode(proof).decode(),
            )
            proof_url = project(alice, url)["awards"][0]["file"]["url"]
            start = time.monotonic()
            saved = transfer("backup", active, archive)
            backup_seconds = time.monotonic() - start
            cmd(bob, url, "chat", room=room, text="备份之后的消息")
        start = time.monotonic()
        assert transfer("restore", archive, restored) == saved
        with service(restored) as url:
            alice, bob = [student(url, name, "login") for name in ("发起人", "队友")]
            p = project(alice, url)
            assert (
                p["workTitle"] == "恢复演练作品" and project(bob, url)["room"] == room
            )
            assert [c["text"] for c in p["chats"] if "text" in c] == ["请核对定稿"]
            assert p["files"][p["chats"][1]["file"]]["id"] == old
            assert [f["id"] for f in p["files"] if f.get("final")] == [new]
            for fid, body in ((old, original_bytes), (new, final_bytes)):
                reply = bob.get(url + "/api/files/" + fid, timeout=10)
                reply.raise_for_status()
                assert (
                    hashlib.sha256(reply.content).digest()
                    == hashlib.sha256(body).digest()
                )
            package = bob.get(url + "/api/final/ugnas", timeout=10)
            package.raise_for_status()
            with zipfile.ZipFile(io.BytesIO(package.content)) as z:
                assert [z.read(n) for n in z.namelist()] == [final_bytes]
            assert alice.get(url + proof_url, timeout=10).content == proof
            assert bob.get(url + proof_url, timeout=10).status_code == 404
            restore_seconds = time.monotonic() - start
        try:
            transfer("restore", archive, active)
        except FileExistsError:
            pass
        else:
            raise AssertionError("目标目录已存在时应当停止")
        damaged = root / "damaged"
        shutil.copytree(archive, damaged)
        with (damaged / "fieldwork.sqlite3").open("ab") as f:
            f.write(b"bad")
        try:
            transfer("restore", damaged, root / "rejected")
        except ValueError:
            pass
        else:
            raise AssertionError("损坏备份未被拒绝")
        assert not (root / "rejected").exists()
        print(
            f"PASS · live backup {backup_seconds:.2f}s · restore, boot, sign-in and content checks {restore_seconds:.2f}s · {(archive / 'fieldwork.sqlite3').stat().st_size} bytes"
        )


if __name__ == "__main__":
    run()
