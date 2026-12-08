# -*- coding: utf-8 -*-
"""MydirAdmin · 注入栏目管理端（8050）。

独立项目，与 NovaOS-Stealth 只通过共享文件 data/inject.json 联动：
控制原平台页面里「我的 → 管理 → 管理页面」的栏目名、文章标题、
链接地址与正文说明。两种网络模式（DNS 劫持 / 电脑热点）下，
平板直接访问 http://<电脑IP>:8050 即可打开本页。

Loshop & Cpt
"""
import ipaddress
import json
import os
import shutil
import tempfile
import threading
import time
import uuid

from flask import (Flask, jsonify, redirect, render_template, request,
                   send_from_directory, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from hijack import log
from hijack import dns as dns_state
from hijack import inject as inject_state
from hijack import config as net_config

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(HERE, "data")
INJECT_PATH = os.path.join(DATA_DIR, "inject.json")
ADMIN_PATH = os.path.join(DATA_DIR, "admin.json")
TOKEN_PATH = os.path.join(DATA_DIR, "tokens.json")
UPLOAD_DIR = os.path.join(DATA_DIR, "files")
SECRET_PATH = os.path.join(DATA_DIR, "secret.key")
PORT = int(os.environ.get("MYDIR_PORT", "8050") or 8050)

DEFAULT_PASSWORD = "admin123"

DEFAULT_INJECT = {
    "enable": True,
    "topic_name": "我的",
    "col_name": "管理",
    "page_title": "管理页面",
    "link_url": "",
    "content_text": "",
    "ids": {"topic": 990001, "col": 990002, "page": 990003},
}

HOTSPOT_PREFIXES = ("192.168.137.", "192.168.43.", "172.20.10.")


# ----------------------------- 文件读写 -----------------------------
def _load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else dict(default)
    except Exception:
        return dict(default)


def _load_list(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_json(path, data):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".mydir-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _ensure_files():
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.isfile(INJECT_PATH):
        _save_json(INJECT_PATH, DEFAULT_INJECT)
    if not os.path.isfile(ADMIN_PATH):
        _save_json(ADMIN_PATH, {
            "hash": generate_password_hash(DEFAULT_PASSWORD),
            "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
        })
    if not os.path.isfile(SECRET_PATH):
        with open(SECRET_PATH, "w", encoding="utf-8") as f:
            f.write(uuid.uuid4().hex)


def _secret_key():
    try:
        with open(SECRET_PATH, "r", encoding="utf-8") as f:
            key = f.read().strip()
        if not key:
            raise ValueError("Empty session secret")
        return key
    except OSError as exc:
        raise RuntimeError("Cannot read session secret: %s" % SECRET_PATH) from exc


def _admin():
    return _load_json(ADMIN_PATH, {})


def _inject():
    data = dict(DEFAULT_INJECT)
    data.update(_load_json(INJECT_PATH, {}))
    ids = dict(DEFAULT_INJECT["ids"])
    if isinstance(data.get("ids"), dict):
        ids.update(data["ids"])
    data["ids"] = ids
    return data


def _admin_hint():
    """首次启动时登录页提示默认密码。"""
    return FIRST_RUN


FIRST_RUN = not os.path.isfile(ADMIN_PATH)
_config_lock = threading.RLock()


# ----------------------------- 本机地址 -----------------------------
def local_ips():
    """与 DNS 劫持共用同一套地址筛选，避免管理页显示 169.254.x。"""
    return inject_state.local_ips()


def _address_info():
    ips = local_ips()
    hotspot = next((ip for ip in ips if ip.startswith(HOTSPOT_PREFIXES)), "")
    lan = next((ip for ip in ips if not ip.startswith(HOTSPOT_PREFIXES)), "")
    urls = []
    if hotspot:
        urls.append({"mode": "热点模式", "url": "http://%s:%d" % (hotspot, PORT)})
    if lan:
        urls.append({"mode": "局域网 / DNS 模式", "url": "http://%s:%d" % (lan, PORT)})
    if not urls:
        urls.append({"mode": "本机", "url": "http://127.0.0.1:%d" % PORT})
    return {"ips": ips, "hotspot": hotspot, "lan": lan, "urls": urls}


# ----------------------------- 校验 -----------------------------
def _clean_text(value, limit, fallback):
    text = str(value or "").strip()
    if not text:
        text = fallback
    return text[:limit]


def _validate(payload):
    """返回 (清洗后的配置, 错误信息)。"""
    data = _inject()
    enable = bool(payload.get("enable", data["enable"]))
    topic_name = _clean_text(payload.get("topic_name"), 8, "我的")
    col_name = _clean_text(payload.get("col_name"), 8, "管理")
    page_title = _clean_text(payload.get("page_title"), 20, "管理页面")
    link_url = str(payload.get("link_url") or "").strip()
    if link_url and not link_url.lower().startswith(("http://", "https://")):
        return None, "链接地址需以 http:// 或 https:// 开头（留空则自动使用本机 IP:8050）"
    if len(link_url) > 200:
        return None, "链接地址过长"
    content_text = str(payload.get("content_text") or "").strip()[:300]
    out = {
        "enable": enable,
        "topic_name": topic_name,
        "col_name": col_name,
        "page_title": page_title,
        "link_url": link_url,
        "content_text": content_text,
        "ids": data["ids"],
        "extra_cols": data.get("extra_cols") or [],
    }
    return out, None


def _validate_extras(cols):
    """校验新建的栏目与文章，并为新增项分配 ID（不动默认「管理」栏目）。"""
    if not isinstance(cols, list):
        return None, "数据结构错误"
    if len(cols) > 20:
        return None, "栏目最多 20 个"
    base = _inject()
    old = {}
    used = set()
    for key in ("topic", "col", "page"):
        used.add(int(base["ids"][key]))
    for col in base.get("extra_cols") or []:
        old[col["id"]] = {pg["id"] for pg in col["pages"]}
        used.add(col["id"])
        used.update(old[col["id"]])
    counter = [990010]

    def take_id():
        while counter[0] in used:
            counter[0] += 1
        value = counter[0]
        used.add(value)
        counter[0] += 1
        return value

    result = []
    seen = set()
    for col in cols:
        if not isinstance(col, dict):
            continue
        name = str(col.get("name") or "").strip()
        if not name:
            return None, "栏目名称不能为空"
        if len(name) > 10:
            return None, "栏目名称最多 10 个字"
        try:
            cid = int(col.get("id"))
        except (TypeError, ValueError):
            cid = 0
        if cid not in old or cid in seen:
            cid = take_id()
        seen.add(cid)
        pages = []
        raw_pages = col.get("pages") or []
        if not isinstance(raw_pages, list) or len(raw_pages) > 30:
            return None, "每个栏目最多 30 篇文章"
        for pg in raw_pages:
            if not isinstance(pg, dict):
                continue
            title = str(pg.get("title") or "").strip()
            if not title:
                return None, "文章标题不能为空"
            if len(title) > 20:
                return None, "文章标题最多 20 个字"
            content = str(pg.get("content") or "")[:3000]
            try:
                pid = int(pg.get("id"))
            except (TypeError, ValueError):
                pid = 0
            if pid not in old.get(cid, set()) or pid in seen:
                pid = take_id()
            seen.add(pid)
            pages.append({"id": pid, "title": title, "content": content})
        result.append({"id": cid, "name": name, "pages": pages})
    return result, None


def _valid_ipv4(value):
    try:
        ipaddress.IPv4Address(str(value).strip())
        return True
    except ValueError:
        return False


def _valid_target(value):
    """转发目标只接受 http://host:port 或 host:port。"""
    text = str(value or "").strip()
    if not text:
        return False
    if "://" not in text:
        text = "http://" + text
    try:
        from urllib.parse import urlsplit
        parsed = urlsplit(text)
        if parsed.scheme.lower() != "http" or not parsed.hostname:
            return False
        port = parsed.port or 80
        return 0 < port <= 65535
    except ValueError:
        return False


def _validate_network(payload):
    """校验 Host IP 白名单与可选的转发目标。"""
    hosts = payload.get("ip_hosts")
    if not isinstance(hosts, list):
        return None, "IP 白名单格式错误"
    cleaned = []
    for item in hosts:
        ip = str(item or "").strip()
        if not ip:
            continue
        if not _valid_ipv4(ip):
            return None, "无效的 IPv4 地址：%s" % ip
        if ip not in cleaned:
            cleaned.append(ip)
    if len(cleaned) > 50:
        return None, "白名单最多 50 个 IP"

    targets = payload.get("ip_host_targets")
    clean_targets = {}
    if targets is not None:
        if not isinstance(targets, dict):
            return None, "转发目标格式错误"
        for key, value in targets.items():
            ip = str(key or "").strip()
            target = str(value or "").strip()
            if not ip and not target:
                continue
            if not _valid_ipv4(ip):
                return None, "转发目标的 IP 无效：%s" % ip
            if not target:
                continue
            if not _valid_target(target):
                return None, "转发目标格式错误：%s（应为 host:port）" % target
            if ip not in cleaned:
                return None, "转发目标 %s 不在白名单中" % ip
            clean_targets[ip] = target
    return {"ip_hosts": cleaned, "ip_host_targets": clean_targets}, None


# ----------------------------- Flask -----------------------------
app = Flask(__name__)
_ensure_files()
app.config.update(
    SECRET_KEY=_secret_key(),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    JSON_AS_ASCII=False,
    MAX_CONTENT_LENGTH=48 * 1024 * 1024,
)


def logged_in():
    return bool(session.get("ok"))


@app.after_request
def _access_log(resp):
    """记录管理页访问，并禁止缓存（WebView 缓存旧页面会导致新功能不生效）。"""
    if request.path in ("/", "/login", "/logout"):
        log.write("ADMIN", "%s %s → %d（来自 %s）" % (
            request.method, request.path, resp.status_code, request.remote_addr))
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        password = request.form.get("password", "")
        admin = _admin()
        if check_password_hash(str(admin.get("hash", "")), password):
            session["ok"] = True
            return redirect(url_for("index"))
        return render_template("login.html", error="密码错误", first_run=_admin_hint())
    return render_template("login.html", error="", first_run=_admin_hint())


@app.route("/logout", methods=["POST", "GET"])
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
def index():
    if not logged_in():
        return redirect(url_for("login"))
    return render_template("index.html")


def _inject_url(data=None):
    """当前注入文章实际指向的地址（配置为空时回落到本机地址）。"""
    data = data or _inject()
    url = str(data.get("link_url") or "").strip()
    if url:
        return url
    info = _address_info()
    if os.environ.get("MYDIR_NETWORK_MODE", "").lower() == "lan":
        host = info["lan"] or "127.0.0.1"
    else:
        host = info["hotspot"] or info["lan"] or "127.0.0.1"
    return "http://%s:%d" % (host, PORT)


@app.route("/api/status")
def api_status():
    if not logged_in():
        return jsonify({"ok": False, "error": "未登录"}), 401
    info = _address_info()
    info.update({
        "ok": True,
        "port": PORT,
        "config_path": INJECT_PATH,
        "config_exists": os.path.isfile(INJECT_PATH),
        "config_mtime": (time.strftime("%Y-%m-%d %H:%M:%S",
                                       time.localtime(os.path.getmtime(INJECT_PATH)))
                         if os.path.isfile(INJECT_PATH) else ""),
        "inject_url": _inject_url(),
        "log_path": log.path(),
        "dns": dict(dns_state.STATE),
    })
    return jsonify(info)


@app.route("/api/network", methods=["GET", "POST"])
def api_network():
    """HTTP 代理 Host 白名单：允许用 IP 直连的请求通过，并可指定转发后端。"""
    if not logged_in():
        return jsonify({"ok": False, "error": "未登录"}), 401
    if request.method == "GET":
        net = net_config.network()
        return jsonify({
            "ok": True,
            "ip_hosts": net.get("ip_hosts") or [],
            "ip_host_targets": net.get("ip_host_targets") or {},
            "local_ips": local_ips(),
            "http_port": int(net.get("http_port") or 80),
            "admin_port": int(net.get("admin_port") or PORT),
        })
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "数据结构错误"}), 400
    with _config_lock:
        cleaned, error = _validate_network(payload)
        if error:
            return jsonify({"ok": False, "error": error}), 400
        data = _load_json(net_config.NET_PATH, net_config.DEFAULTS)
        data.update(cleaned)
        _save_json(net_config.NET_PATH, data)
        net_config.clear_cache()
    log.write("ADMIN", "IP 白名单已保存：%s" % (
        ", ".join(cleaned["ip_hosts"]) or "（空）"))
    return jsonify(dict(ok=True, **cleaned))


@app.route("/api/inject", methods=["GET", "POST"])
def api_inject():
    if not logged_in():
        return jsonify({"ok": False, "error": "未登录"}), 401
    if request.method == "GET":
        return jsonify({"ok": True, "data": _inject()})
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "数据结构错误"}), 400
    with _config_lock:
        cleaned, error = _validate(payload)
        if error:
            return jsonify({"ok": False, "error": error}), 400
        _save_json(INJECT_PATH, cleaned)
    log.write("ADMIN", "注入配置已保存：%s › %s › %s → %s" % (
        cleaned["topic_name"], cleaned["col_name"], cleaned["page_title"],
        cleaned["link_url"] or "本机IP:8050"))
    return jsonify({"ok": True, "data": cleaned})


@app.route("/api/extras", methods=["GET", "POST"])
def api_extras():
    """「我的」下新增的栏目 / 文章（不影响默认「管理」栏目）。"""
    if not logged_in():
        return jsonify({"ok": False, "error": "未登录"}), 401
    if request.method == "GET":
        return jsonify({"ok": True, "cols": _inject().get("extra_cols") or []})
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "数据结构错误"}), 400
    with _config_lock:
        cols, error = _validate_extras(payload.get("cols"))
        if error:
            return jsonify({"ok": False, "error": error}), 400
        data = _inject()
        data["extra_cols"] = cols
        _save_json(INJECT_PATH, data)
    total = sum(len(col["pages"]) for col in cols)
    log.write("ADMIN", "栏目与文章已保存：%d 个栏目 / %d 篇文章" % (len(cols), total))
    return jsonify({"ok": True, "cols": cols})


@app.route("/api/tokens", methods=["GET"])
def api_tokens():
    """经劫持的平台请求凭据记录（按 token 去重，最近在前）。"""
    if not logged_in():
        return jsonify({"ok": False, "error": "未登录"}), 401
    return jsonify({"ok": True, "items": _load_list(TOKEN_PATH)})


@app.route("/api/tokens/clear", methods=["POST"])
def api_tokens_clear():
    if not logged_in():
        return jsonify({"ok": False, "error": "未登录"}), 401
    _save_json(TOKEN_PATH, [])
    return jsonify({"ok": True})


@app.route("/api/password", methods=["POST"])
def api_password():
    if not logged_in():
        return jsonify({"ok": False, "error": "未登录"}), 401
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "数据结构错误"}), 400
    old = str(payload.get("old") or "")
    new = str(payload.get("new") or "")
    admin = _admin()
    if not check_password_hash(str(admin.get("hash", "")), old):
        return jsonify({"ok": False, "error": "原密码不正确"}), 400
    if not (2 <= len(new) <= 32):
        return jsonify({"ok": False, "error": "新密码需为 2-32 位"}), 400
    _save_json(ADMIN_PATH, {
        "hash": generate_password_hash(new),
        "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
    return jsonify({"ok": True})


@app.route("/api/logs")
def api_logs():
    """运行日志（DNS / HTTP 代理 / 启动信息），用于排查注入是否生效。"""
    if not logged_in():
        return jsonify({"ok": False, "error": "未登录"}), 401
    limit = request.args.get("limit", "200")
    return jsonify({"ok": True, "items": log.recent(limit),
                    "path": log.path()})


@app.route("/api/logs/clear", methods=["POST"])
def api_logs_clear():
    if not logged_in():
        return jsonify({"ok": False, "error": "未登录"}), 401
    log.clear()
    log.write("ADMIN", "日志缓冲已清空（磁盘文件保留）")
    return jsonify({"ok": True})


@app.route("/api/upload", methods=["POST"])
def api_upload():
    """管理页上传本机文件到专栏：存到 data/files，返回可在正文引用的占位名。"""
    if not logged_in():
        return jsonify({"ok": False, "error": "未登录"}), 401
    item = request.files.get("file")
    if item is None or not item.filename:
        return jsonify({"ok": False, "error": "没有选择文件"}), 400
    original = os.path.basename(item.filename.replace("\\", "/")).strip() or "file"
    raw_ext = os.path.splitext(original)[1].lower()
    ext = "." + "".join(ch for ch in raw_ext[1:] if ch.isalnum())[:8] if raw_ext else ""
    stored = uuid.uuid4().hex[:12] + ext
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    item.save(os.path.join(UPLOAD_DIR, stored))
    size = os.path.getsize(os.path.join(UPLOAD_DIR, stored))
    log.write("ADMIN", "上传文件 %s → %s（%d 字节）" % (original, stored, size))
    return jsonify({"ok": True, "stored": stored, "name": original, "size": size})


@app.route("/api/fs")
def api_fs():
    """浏览本机磁盘，供管理页远程选择电脑上的文件。"""
    if not logged_in():
        return jsonify({"ok": False, "error": "未登录"}), 401
    path = request.args.get("path") or (os.environ.get("USERPROFILE") or "C:\\")
    path = os.path.abspath(os.path.normpath(path))
    if not os.path.isdir(path):
        return jsonify({"ok": False, "error": "目录不存在或无权限"}), 400
    items = []
    try:
        names = sorted(os.listdir(path), key=lambda n: n.lower())
    except OSError as e:
        log.warn("ADMIN", "读取目录失败 %s：%s" % (path, e))
        return jsonify({"ok": False, "error": "无权限读取该目录"}), 400
    for name in names[:600]:
        if name.startswith("."):
            continue
        full = os.path.join(path, name)
        try:
            is_dir = os.path.isdir(full)
            size = 0 if is_dir else os.path.getsize(full)
        except OSError:
            continue
        items.append({"name": name, "dir": is_dir, "size": size})
    items.sort(key=lambda it: (not it["dir"], it["name"].lower()))
    parent = os.path.dirname(path)
    if parent == path:
        parent = ""
    return jsonify({"ok": True, "path": path, "parent": parent,
                    "items": items, "roots": _fs_roots()})


def _fs_roots():
    roots = []
    home = os.environ.get("USERPROFILE") or ""
    if home and os.path.isdir(home):
        roots.append(home)
    for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        drive = letter + ":\\"
        if os.path.isdir(drive):
            roots.append(drive)
    return roots


@app.route("/api/attach", methods=["POST"])
def api_attach():
    """把远程选中的本机文件复制到 data/files，返回可写进正文的占位名。"""
    if not logged_in():
        return jsonify({"ok": False, "error": "未登录"}), 401
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "数据结构错误"}), 400
    src = os.path.abspath(os.path.normpath(str(payload.get("path") or "")))
    if not os.path.isfile(src):
        return jsonify({"ok": False, "error": "文件不存在"}), 400
    if os.path.getsize(src) > app.config.get("MAX_CONTENT_LENGTH", 48 * 1024 * 1024):
        return jsonify({"ok": False, "error": "文件超过 48MB"}), 400
    original = os.path.basename(src) or "file"
    raw_ext = os.path.splitext(original)[1].lower()
    ext = "." + "".join(ch for ch in raw_ext[1:] if ch.isalnum())[:8] if raw_ext else ""
    stored = uuid.uuid4().hex[:12] + ext
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    shutil.copyfile(src, os.path.join(UPLOAD_DIR, stored))
    size = os.path.getsize(os.path.join(UPLOAD_DIR, stored))
    log.write("ADMIN", "远程选择文件 %s → %s（%d 字节）" % (src, stored, size))
    return jsonify({"ok": True, "stored": stored, "name": original, "size": size})


@app.route("/files/<path:name>")
def files(name):
    """专栏文章里引用的附件（平板直接下载/预览，不需要登录）。"""
    return send_from_directory(UPLOAD_DIR, name)


@app.route("/api/reset", methods=["POST"])
def api_reset():
    """恢复默认注入内容（不影响密码）。"""
    if not logged_in():
        return jsonify({"ok": False, "error": "未登录"}), 401
    with _config_lock:
        _save_json(INJECT_PATH, DEFAULT_INJECT)
    return jsonify({"ok": True, "data": _inject()})


if __name__ == "__main__":
    info = _address_info()
    print("MydirAdmin 已启动（端口 %d）" % PORT)
    for item in info["urls"]:
        print("  %s：%s" % (item["mode"], item["url"]))
    if _admin_hint():
        print("  首次启动默认密码：%s（登录后请修改）" % DEFAULT_PASSWORD)
    print("  注入配置：%s" % INJECT_PATH)
    app.run(host="0.0.0.0", port=PORT, threaded=True)
