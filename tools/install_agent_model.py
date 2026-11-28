"""Download the verified Qwen model for offline project conversations."""

import hashlib
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

import requests

NAME = "qwen2.5-1.5b-instruct-q4_k_m.gguf"
SIZE = 1117320736
SHA = "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"
SOURCES = [
    "https://www.modelscope.cn/api/v1/models/Qwen/Qwen2.5-1.5B-Instruct-GGUF/repo?Revision=master&FilePath="
    + NAME,
    "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/"
    + NAME
    + "?download=true",
    "https://hf-mirror.com/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/"
    + NAME
    + "?download=true",
]


def install():
    folder = (
        Path(os.environ.get("FIELDWORK_DATA", Path.home() / ".fieldwork")) / "models"
    )
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / NAME
    if destination.exists():
        with destination.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() == SHA:
                print("Verified model already installed.")
                return
        raise RuntimeError(
            "Existing model has a different digest; choose another data directory."
        )
    chunks = folder / (NAME + ".chunks")
    chunks.mkdir(exist_ok=True)
    stride = 8 * 1024 * 1024
    parts = list(range(0, SIZE, stride))
    lock = Lock()
    finished = 0

    def fetch(start):
        nonlocal finished
        end = min(SIZE, start + stride) - 1
        part = chunks / str(start)
        if not part.exists() or part.stat().st_size != end - start + 1:
            for attempt in range(12):
                source = SOURCES[attempt % len(SOURCES)]
                try:
                    url = source + "&part=" + str(start) + "&attempt=" + str(attempt)
                    with requests.get(
                        url,
                        headers={
                            "Range": f"bytes={start}-{end}",
                            "Accept-Encoding": "identity",
                        },
                        stream=True,
                        timeout=(9, 30),
                    ) as response:
                        if (
                            response.status_code != 206
                            or response.headers.get("Content-Range")
                            != f"bytes {start}-{end}/{SIZE}"
                        ):
                            raise IOError("Unexpected byte range")
                        data = response.content
                        if len(data) != end - start + 1:
                            raise IOError("Incomplete response")
                        part.write_bytes(data)
                    break
                except (requests.RequestException, OSError):
                    time.sleep(min(attempt, 3))
            else:
                raise IOError(
                    "Failed to download chunk " + str(start) + "; rerun to resume."
                )
        with lock:
            finished += 1
            if finished % 10 == 0 or finished == len(parts):
                print(f"{finished}/{len(parts)} chunks", flush=True)

    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(fetch, parts))
    assembled = folder / (NAME + ".assembling")
    digest = hashlib.sha256()
    with assembled.open("wb") as out:
        for start in parts:
            data = (chunks / str(start)).read_bytes()
            digest.update(data)
            out.write(data)
    if digest.hexdigest() != SHA:
        raise ValueError("Checksum mismatch; the model has not been activated.")
    assembled.replace(destination)
    for start in parts:
        (chunks / str(start)).unlink()
    chunks.rmdir()
    print("Verified and installed:", destination, flush=True)


if __name__ == "__main__":
    install()
