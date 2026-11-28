"""Run an optional local Vulkan model server for the duration of one request."""

import json
import os
import re
import secrets
import socket
import subprocess
import time
from pathlib import Path

import requests

import storage


def executable():
    return Path(
        os.environ.get(
            "FIELDWORK_AGENT_VULKAN",
            storage.DATA / "runtime" / "llama-vulkan" / "llama-server.exe",
        )
    )


class StartupError(RuntimeError):
    pass


def chunks(model, messages, schema, stopped):
    binary = str(executable())
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    key = secrets.token_urlsafe(32)
    base = f"http://127.0.0.1:{port}"
    env = dict(os.environ, LLAMA_API_KEY=key)
    # Some Windows drivers return incorrect prompt logits with cooperative matrices.
    env.setdefault("GGML_VK_DISABLE_COOPMAT", "1")
    env.setdefault("GGML_VK_DISABLE_COOPMAT2", "1")
    try:
        devices = subprocess.run(
            [binary, "--list-devices"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            creationflags=flags,
        )
        listing = devices.stdout + devices.stderr
        preferred = re.search(
            r"^\s*(Vulkan\d+):[^\n]*(?:NVIDIA|Radeon RX|Intel\(R\) Arc)",
            listing,
            re.M | re.I,
        )
        if not re.search(r"^\s*Vulkan\d+:", listing, re.M):
            raise StartupError("未找到可用的 Vulkan 显卡")
        args = [
            binary,
            "-m",
            model,
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "-c",
            "8192",
            "-ngl",
            "99",
            "-np",
            "1",
            "--no-ui",
            "--offline",
            "--no-warmup",
        ]
        if preferred:
            args.extend(["--device", preferred[1]])
        child = subprocess.Popen(
            args,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise StartupError("无法启动本机显卡推理") from exc
    try:
        with requests.Session() as http:
            http.trust_env = False
            http.headers["Authorization"] = "Bearer " + key
            deadline = time.monotonic() + 65
            while child.poll() is None and time.monotonic() < deadline:
                if stopped and stopped():
                    raise InterruptedError("Run cancelled")
                try:
                    if http.get(base + "/health", timeout=1).ok:
                        break
                except requests.RequestException:
                    pass
                time.sleep(0.18)
            else:
                raise StartupError("本机显卡未就绪")
            body = {
                "messages": messages,
                "temperature": 0,
                "max_tokens": 600,
                "stream": True,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "project_reply",
                        "strict": True,
                        "schema": schema,
                    },
                },
            }
            with http.post(
                base + "/v1/chat/completions", json=body, stream=True, timeout=(5, 100)
            ) as response:
                response.raise_for_status()
                for line in response.iter_lines(chunk_size=256):
                    if line.startswith(b"data:"):
                        payload = line[5:].strip()
                        if payload == b"[DONE]":
                            return
                        message = json.loads(payload)
                        if "error" in message:
                            raise ValueError("本机显卡推理失败，请重新运行。")
                        for choice in message.get("choices", []):
                            yield choice["delta"].get("content") or ""
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
