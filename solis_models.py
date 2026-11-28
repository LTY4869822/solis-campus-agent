"""Per-workspace model choice. Credentials live only in this server process."""
import importlib.util
import re
import threading
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from solis_store import database


@dataclass(frozen=True)
class ModelChoice:
    provider: str = "codex"
    endpoint: str = ""
    model: str = ""
    secret: str = field(default="", repr=False)

    @property
    def local(self):
        return urlsplit(self.endpoint).hostname in {"localhost", "127.0.0.1", "::1"}

    def public(self):
        return {"provider": self.provider, "endpoint": self.endpoint, "model": self.model,
                "hasKey": bool(self.secret), "local": self.local}


_lock = threading.RLock()
_keys = {}


def current_choice(owner):
    with _lock, database() as db:
        row = db.execute("SELECT provider,endpoint,model FROM model_config WHERE owner=?", (owner,)).fetchone()
        if not row:
            return ModelChoice()
        return ModelChoice(*row, secret=_keys.get((owner, row["endpoint"]), ""))


def save_choice(owner, data):
    if not isinstance(data, dict) or data.get("provider") not in ("codex", "compatible"):
        raise ValueError("请选择有效的执行器")
    endpoint = data.get("endpoint", "")
    model = data.get("model", "")
    key = data.get("key", "")
    if not all(isinstance(value, str) for value in (endpoint, model, key)):
        raise ValueError("模型设置的字段格式错误")
    endpoint, model, key = endpoint.strip().rstrip("/"), model.strip(), key.strip()
    if data["provider"] == "codex":
        endpoint = model = key = ""
    else:
        if not re.fullmatch(r"[\w.:/@+-]{1,180}", model):
            raise ValueError("请填写服务商提供的模型 ID")
        parsed = urlsplit(endpoint)
        local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        if (not parsed.hostname or parsed.username is not None or parsed.password is not None
                or parsed.port == 0 or parsed.fragment or parsed.query or len(endpoint) > 1000
                or re.search(r'[\s\\\x00-\x1f]', endpoint)
                or not (parsed.scheme == "https" or (local and parsed.scheme == "http"))):
            raise ValueError("接口地址须为 HTTPS，本机接口也支持 HTTP。地址中不能包含凭据、查询参数或片段")
        if len(key) > 4096 or any(ord(c) < 33 or ord(c) > 126 for c in key):
            raise ValueError("密钥格式错误")
    with _lock:
        previous = current_choice(owner)
        if data["provider"] == "compatible" and not key and previous.endpoint == endpoint:
            key = previous.secret
        choice = ModelChoice(data["provider"], endpoint, model, key)
        if choice.provider == "compatible" and not choice.local and not key:
            raise ValueError("请为这个接口输入密钥")
        with database(True) as db:
            db.execute("INSERT OR REPLACE INTO model_config VALUES(?,?,?,?)",
                       (owner, choice.provider, endpoint, model))
        _keys.pop((owner, previous.endpoint), None)
        if key:
            _keys[owner, endpoint] = key
        return choice


def compatible_installed():
    return importlib.util.find_spec("pydantic_ai") is not None

