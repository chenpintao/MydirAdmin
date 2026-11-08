# -*- coding: utf-8 -*-
"""运行日志：写文件 + 内存环形缓冲（供 8050 页面查看）。

日志文件 logs/mydir.log，超过 2MB 自动滚动为 mydir.log.1。
行格式：2026-11-08 12:00:00 [DNS] INFO 内容
线程安全，DNS / HTTP 代理 / 管理端共用。
Loshop & Cpt
"""
import os
import threading
import time
import traceback
from collections import deque

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_DIR = os.path.join(HERE, "logs")
LOG_PATH = os.path.join(LOG_DIR, "mydir.log")
MAX_BYTES = 2 * 1024 * 1024
RING_MAX = 600

_lock = threading.Lock()
_ring = deque(maxlen=RING_MAX)


def ensure_dir():
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
    except Exception:
        pass


def _rotate(size):
    """超过上限时滚动一次（只保留一份历史，避免日志无限增长）。"""
    try:
        if os.path.getsize(LOG_PATH) + size > MAX_BYTES:
            old = LOG_PATH + ".1"
            if os.path.isfile(old):
                os.remove(old)
            os.replace(LOG_PATH, old)
    except Exception:
        pass


def write(tag, msg, level="INFO"):
    """写一行日志。tag 例如 DNS / HTTP / ADMIN / BOOT。"""
    line = "%s [%s] %s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"),
                              tag, level, str(msg).replace("\n", " | "))
    with _lock:
        _ring.append(line)
        try:
            ensure_dir()
            _rotate(len(line.encode("utf-8", "ignore")) + 2)
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass
    try:
        print(line, flush=True)
    except Exception:
        pass
    return line


def warn(tag, msg):
    return write(tag, msg, "WARN")


def error(tag, msg, exc=None):
    """记录错误；带异常时追加类型与堆栈。"""
    detail = str(msg)
    if exc is not None:
        detail += " | %s: %s" % (type(exc).__name__, exc)
        tb = traceback.format_exc()
        if tb and tb.strip() != "NoneType: None":
            detail += " | " + " | ".join(
                row.strip() for row in tb.strip().splitlines()[-6:])
    return write(tag, detail, "ERROR")


def recent(limit=200):
    """最近日志（时间正序）。"""
    with _lock:
        items = list(_ring)
    try:
        limit = max(1, min(int(limit), RING_MAX))
    except Exception:
        limit = 200
    return items[-limit:]


def clear():
    """清空内存缓冲（磁盘文件保留，便于事后排查）。"""
    with _lock:
        _ring.clear()


def path():
    return LOG_PATH
