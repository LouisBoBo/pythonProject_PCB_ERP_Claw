"""
本地会话持久化（Mongo 不可用时的可靠兜底）。

存储目录：{项目根}/data/local_sessions/
  - owners.json          {thread_id: user_id}
  - titles.json          {thread_id: title}
  - meta.json            {thread_id: {updated_at, created_at}}
  - messages/{thread_id}.json  展示消息列表
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parents[2]
_BASE = _ROOT / "data" / "local_sessions"
_MSG_DIR = _BASE / "messages"
_OWNERS = _BASE / "owners.json"
_TITLES = _BASE / "titles.json"
_META = _BASE / "meta.json"
_lock = threading.RLock()


def _ensure_dirs() -> None:
    _MSG_DIR.mkdir(parents=True, exist_ok=True)


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        logger.warning("读取本地会话文件失败 %s: %s", path, e)
        return default


def _write_json(path: Path, data: Any) -> None:
    _ensure_dirs()
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    tmp.replace(path)


def bind_owner(thread_id: str, user_id: str) -> None:
    if not thread_id or not user_id:
        return
    with _lock:
        owners = _read_json(_OWNERS, {})
        if thread_id not in owners:
            owners[thread_id] = user_id
            _write_json(_OWNERS, owners)


def get_owner(thread_id: str) -> Optional[str]:
    with _lock:
        return _read_json(_OWNERS, {}).get(thread_id)


def thread_ids_for_user(user_id: str) -> List[str]:
    with _lock:
        owners = _read_json(_OWNERS, {})
        return [tid for tid, uid in owners.items() if uid == user_id]


def all_thread_ids() -> List[str]:
    with _lock:
        owners = set(_read_json(_OWNERS, {}).keys())
        _ensure_dirs()
        for p in _MSG_DIR.glob("*.json"):
            owners.add(p.stem)
        return list(owners)


def set_title(thread_id: str, title: str) -> None:
    if not thread_id or not title:
        return
    with _lock:
        titles = _read_json(_TITLES, {})
        titles[thread_id] = title
        _write_json(_TITLES, titles)
        _touch_meta(thread_id)


def get_title(thread_id: str) -> Optional[str]:
    with _lock:
        return _read_json(_TITLES, {}).get(thread_id)


def _touch_meta(thread_id: str) -> None:
    meta = _read_json(_META, {})
    now = datetime.now().isoformat()
    entry = meta.get(thread_id) or {}
    if "created_at" not in entry:
        entry["created_at"] = now
    entry["updated_at"] = now
    meta[thread_id] = entry
    _write_json(_META, meta)


def get_updated_at(thread_id: str) -> datetime:
    with _lock:
        meta = _read_json(_META, {})
        raw = (meta.get(thread_id) or {}).get("updated_at")
        if raw:
            try:
                return datetime.fromisoformat(raw)
            except ValueError:
                pass
        msg_path = _MSG_DIR / f"{thread_id}.json"
        if msg_path.exists():
            return datetime.fromtimestamp(msg_path.stat().st_mtime)
        return datetime.now()


def save_messages(thread_id: str, messages: List[Dict[str, Any]]) -> bool:
    if not thread_id:
        return False
    try:
        with _lock:
            _ensure_dirs()
            path = _MSG_DIR / f"{thread_id}.json"
            _write_json(path, messages)
            _touch_meta(thread_id)
        return True
    except Exception:
        logger.exception("本地保存展示消息失败 thread_id=%s", thread_id)
        return False


def load_messages(thread_id: str) -> Optional[List[Dict[str, Any]]]:
    if not thread_id:
        return None
    with _lock:
        path = _MSG_DIR / f"{thread_id}.json"
        if not path.exists():
            return None
        data = _read_json(path, None)
        if isinstance(data, list):
            return data
        return None


def delete_session(thread_id: str) -> bool:
    if not thread_id:
        return False
    with _lock:
        try:
            path = _MSG_DIR / f"{thread_id}.json"
            if path.exists():
                path.unlink()
            for p in (_OWNERS, _TITLES, _META):
                data = _read_json(p, {})
                if thread_id in data:
                    del data[thread_id]
                    _write_json(p, data)
            return True
        except Exception:
            logger.exception("本地删除会话失败 thread_id=%s", thread_id)
            return False


def thread_exists(thread_id: str) -> bool:
    if not thread_id:
        return False
    with _lock:
        if thread_id in _read_json(_OWNERS, {}):
            return True
        return (_MSG_DIR / f"{thread_id}.json").exists()
