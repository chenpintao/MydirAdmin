# -*- coding: utf-8 -*-
"""独立劫持项目 · 运行配置（data/network.json）。"""
import json
import os

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(HERE, "data")
NET_PATH = os.path.join(DATA_DIR, "network.json")

DEFAULTS = {
    "api_hosts": ["sxz.api.zykj.org"],
    "web_hosts": ["sxz.school.zykj.org"],
    "hijack_hosts": ["sxz.api.zykj.org", "sxz.school.zykj.org"],
    "dns_upstreams": ["223.5.5.5", "1.1.1.1"],
    "http_port": 80,
    "admin_port": 8050,
    "dns_port": 53,
    # HTTP 代理 Host 白名单：Host 为这些 IP 的请求不再 404。
    # ip_host_targets 可选，把某个 IP 反代到指定后端，如 {"192.168.1.34": "127.0.0.1:8090"}。
    "ip_hosts": [],
    "ip_host_targets": {},
}

_cache = {"mtime": 0, "data": None}


def ensure():
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.isfile(NET_PATH):
        with open(NET_PATH, "w", encoding="utf-8") as f:
            json.dump(DEFAULTS, f, ensure_ascii=False, indent=2)


def network():
    ensure()
    try:
        mtime = os.path.getmtime(NET_PATH)
    except OSError:
        return dict(DEFAULTS)
    if _cache["data"] and _cache["mtime"] == mtime:
        return _cache["data"]
    try:
        with open(NET_PATH, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        return dict(DEFAULTS)
    data = dict(DEFAULTS)
    if isinstance(raw, dict):
        for key in DEFAULTS:
            if key in raw:
                data[key] = raw[key]
    _cache.update(mtime=mtime, data=data)
    return data


def hosts(key):
    values = network().get(key) or []
    return {str(x).strip().lower() for x in values if str(x).strip()}


def ip_host_targets():
    """Host IP → 转发目标（host:port 或 http 地址），忽略空值。"""
    raw = network().get("ip_host_targets")
    targets = {}
    if isinstance(raw, dict):
        for key, value in raw.items():
            host = str(key).strip().lower()
            target = str(value or "").strip()
            if host and target:
                targets[host] = target
    return targets


def clear_cache():
    """保存 network.json 后强制重新读取。"""
    _cache.update(mtime=0, data=None)
