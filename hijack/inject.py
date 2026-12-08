# -*- coding: utf-8 -*-
"""注入内容：从 data/inject.json 读配置，构造平台三个接口的响应。

与无关系统完全解耦：不依赖任何外部框架，仅用标准库。
"""
import json
import os
import re
import socket
import time
from html import escape
from urllib.parse import parse_qs, quote

from hijack import config

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(HERE, "data")
INJECT_PATH = os.path.join(DATA_DIR, "inject.json")

DEFAULT_SETTINGS = {
    "enable": True,
    "topic_name": "我的",
    "col_name": "管理",
    "page_title": "管理页面",
    "link_url": "",
    "content_text": "",
    "ids": {"topic": 990001, "col": 990002, "page": 990003},
    "extra_cols": [],
}

_cache = {"mtime": 0, "data": None}


def _clean_extras(raw):
    """校验「新建栏目 / 新建文章」数据：id 数字、名称与标题必填。"""
    out = []
    if not isinstance(raw, list):
        return out
    for col in raw[:20]:
        if not isinstance(col, dict):
            continue
        try:
            cid = int(col.get("id"))
        except (TypeError, ValueError):
            continue
        name = str(col.get("name") or "").strip()[:10]
        if not name:
            continue
        pages = []
        raw_pages = col.get("pages") or []
        if not isinstance(raw_pages, list):
            continue
        for pg in raw_pages[:30]:
            if not isinstance(pg, dict):
                continue
            try:
                pid = int(pg.get("id"))
            except (TypeError, ValueError):
                continue
            title = str(pg.get("title") or "").strip()[:20]
            if not title:
                continue
            pages.append({"id": pid, "title": title,
                          "content": str(pg.get("content") or "")[:3000]})
        out.append({"id": cid, "name": name, "pages": pages})
    return out


def ensure():
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.isfile(INJECT_PATH):
        with open(INJECT_PATH, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_SETTINGS, f, ensure_ascii=False, indent=2)


def settings():
    ensure()
    try:
        mtime = os.path.getmtime(INJECT_PATH)
    except OSError:
        return dict(DEFAULT_SETTINGS)
    if _cache["data"] and _cache["mtime"] == mtime:
        return _cache["data"]
    try:
        with open(INJECT_PATH, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        return dict(DEFAULT_SETTINGS)
    if not isinstance(raw, dict):
        return dict(DEFAULT_SETTINGS)
    data = dict(DEFAULT_SETTINGS)
    if isinstance(raw, dict):
        for key in ("enable", "topic_name", "col_name", "page_title",
                    "link_url", "content_text"):
            if key in raw:
                data[key] = raw[key]
    ids = dict(DEFAULT_SETTINGS["ids"])
    if isinstance(raw.get("ids"), dict):
        for key in ("topic", "col", "page"):
            try:
                if key in raw["ids"]:
                    ids[key] = int(raw["ids"][key])
            except (TypeError, ValueError):
                pass
    data["ids"] = ids
    data["extra_cols"] = _clean_extras(raw.get("extra_cols") if isinstance(raw, dict) else None)
    _cache.update(mtime=mtime, data=data)
    return data


# ----------------------------- 本机地址 -----------------------------
HOTSPOT_PREFIXES = ("192.168.137.", "192.168.43.", "172.20.10.")


def _is_usable_ip(ip):
    """过滤平板无法访问的地址（回环、未联网网卡的 169.254.x 等）。"""
    try:
        parts = [int(part) for part in str(ip).split(".")]
    except (TypeError, ValueError):
        return False
    if len(parts) != 4 or any(part < 0 or part > 255 for part in parts):
        return False
    # 0.0.0.0 / 127.x 回环 / 255.255.255.255 都不是可连接地址
    if parts[0] in (0, 127) or parts == [255, 255, 255, 255]:
        return False
    # 169.254.x.x 是网卡未拿到 DHCP 时的自动专用地址（APIPA），别的设备不可达
    if parts[0] == 169 and parts[1] == 254:
        return False
    return True


def _route_ip():
    """当前默认路由使用的本机 IP（UDP connect 不会真的发包）。"""
    targets = list(config.network().get("dns_upstreams") or [])
    targets += ["223.5.5.5", "114.114.114.114", "8.8.8.8"]
    for target in targets:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect((target, 53))
            ip = sock.getsockname()[0]
            if _is_usable_ip(ip):
                return ip
        except Exception:
            pass
        finally:
            sock.close()
    return ""


def _windows_ips():
    """Windows 下枚举所有网卡 IPv4（主机名解析可能只返回 169.254 的虚拟网卡）。"""
    if os.name != "nt":
        return []
    try:
        import ctypes
        import struct
        from ctypes import wintypes

        class MIB_IPADDRROW(ctypes.Structure):
            _fields_ = [
                ("dwAddr", wintypes.DWORD),
                ("dwIndex", wintypes.DWORD),
                ("dwMask", wintypes.DWORD),
                ("dwBCastAddr", wintypes.DWORD),
                ("dwReasmSize", wintypes.DWORD),
                ("unused1", wintypes.USHORT),
                ("wType", wintypes.USHORT),
            ]

        size = wintypes.ULONG(0)
        iphlpapi = ctypes.windll.iphlpapi
        iphlpapi.GetIpAddrTable(None, ctypes.byref(size), 0)
        if not size.value:
            return []
        buf = ctypes.create_string_buffer(size.value)
        if iphlpapi.GetIpAddrTable(buf, ctypes.byref(size), 0) != 0:
            return []
        count = ctypes.c_uint32.from_buffer(buf).value
        base = ctypes.addressof(buf) + ctypes.sizeof(ctypes.c_uint32)
        step = ctypes.sizeof(MIB_IPADDRROW)
        ips = []
        for index in range(min(count, 256)):
            row = MIB_IPADDRROW.from_address(base + index * step)
            ips.append(socket.inet_ntoa(struct.pack("<I", row.dwAddr)))
        return ips
    except Exception:
        return []


def local_ips():
    """可被平板访问的本机 IPv4，默认路由地址排在最前面。"""
    candidates = []
    try:
        candidates += socket.gethostbyname_ex(socket.gethostname())[2]
    except Exception:
        pass
    candidates += _windows_ips()
    ips = []
    for ip in candidates:
        if _is_usable_ip(ip) and ip not in ips:
            ips.append(ip)
    main = _route_ip()
    if main:
        if main in ips:
            ips.remove(main)
        ips.insert(0, main)
    return ips


def answer_ip():
    ips = local_ips()
    if os.environ.get("MYDIR_NETWORK_MODE", "").lower() == "lan":
        ips = [ip for ip in ips if not ip.startswith(HOTSPOT_PREFIXES)]
    else:
        for ip in ips:
            if ip.startswith(HOTSPOT_PREFIXES):
                return ip
    return ips[0] if ips else "127.0.0.1"


def admin_url(s=None, port=8050):
    s = s or settings()
    url = str(s.get("link_url") or "").strip()
    if url:
        return url
    return "http://%s:%d" % (answer_ip(), port)


# ----------------------------- 响应构造 -----------------------------
def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _first(value):
    if isinstance(value, (list, tuple)):
        return value[0] if value else None
    return value


def param(name, args, body, content_type):
    value = _first(args.get(name)) if args is not None else None
    if value is not None:
        return str(value)
    if not body:
        return None
    text = body.decode("utf-8", "ignore")
    try:
        if "json" in (content_type or "").lower():
            returned = _first((json.loads(text) or {}).get(name))
        else:
            returned = _first(parse_qs(text).get(name))
    except Exception:
        return None
    return None if returned is None else str(returned)


def _item_payload(page_id, col_id, title):
    now = _now()
    return {
        "id": page_id, "specialColId": col_id,
        "title": title,
        "linkUrl": None, "description": None, "hits": 0, "comments": 0,
        "stars": 0, "collects": 0, "state": 1, "publishTime": now,
        "isTop": True, "isRead": False, "publisher": None,
        "lastModificationTime": now, "lastModifierUserId": None,
        "creationTime": now, "creatorUserId": None,
    }


def _list_payload(s):
    return {"result": {"totalCount": 1,
                       "items": [_item_payload(s["ids"]["page"], s["ids"]["col"],
                                               s["page_title"])]},
            "success": True, "error": None}


def _link_urls(s, port=8050):
    """返回 (主链接, 备用地址)。主链接挂在平台 API 域名下，App 的 WebView 才会放行。"""
    configured = str(s.get("link_url") or "").strip()
    ip_url = "http://%s:%d" % (answer_ip(), port)
    if configured:
        return configured, ""
    # 用网页版同名域名（App 的 WebView 只允许同源跳转），/mydir/ 由本机代理提供
    web = sorted(config.hosts("web_hosts"))
    if web:
        return "http://%s/mydir/" % web[0], ip_url
    hosts = sorted(config.hosts("api_hosts"))
    if hosts:
        return "http://%s/mydir/" % hosts[0], ip_url
    return ip_url, ""


def _detail_body(col_id, page_id, title, content):
    now = _now()
    return {
        "result": {
            "hasStar": False,
            "creatorUser": {"id": 0, "userName": "", "fullName": "Tzy",
                            "gender": 2, "picture": None, "roleType": 2},
            "reads": [],
            "collectUsers": [],
            "id": page_id,
            "specialColId": col_id,
            "title": title,
            "linkUrl": None,
            "description": None,
            "content": content,
            "hits": 0,
            "comments": 0,
            "stars": 0,
            "collects": 0,
            "state": 1,
            "isTop": True,
            "publishTime": now,
            "delayPublishTaskId": None,
            "allowReply": False,
            "isDeleted": False,
            "deleterUserId": None,
            "deletionTime": None,
            "lastModificationTime": now,
            "lastModifierUserId": None,
            "creationTime": now,
            "creatorUserId": None,
        },
        "success": True, "error": None,
    }


_IP_TOKEN = re.compile(r"\{\{?\s*ip\s*\}\}?", re.I)
_FILE_TOKEN = re.compile(r"\{\{\s*file:([A-Za-z0-9_.\-]+)\s*\}\}")


def _file_url(name):
    """上传附件的访问地址：走网页域名 /mydir/files/（与专栏页面同源，WebView 才放行）。"""
    web = sorted(config.hosts("web_hosts"))
    base = ("http://%s/mydir/files/" % web[0]) if web else \
        ("http://%s:8050/files/" % answer_ip())
    return base + quote(name)


def _fill_ip(text):
    """把 {{ip}} / {ip} / 127.0.0.1 换成本机（热点优先）地址，{{file:xxx}} 换成附件地址。"""
    ip = answer_ip()
    text = _IP_TOKEN.sub(ip, str(text or ""))
    text = _FILE_TOKEN.sub(lambda m: _file_url(m.group(1)), text)
    return text.replace("127.0.0.1", ip)


_FILE_TYPES = {
    "pdf": "pdf",
    "doc": "word", "docx": "word",
    "xls": "xls", "xlsx": "xls",
    "ppt": "ppt", "pptx": "ppt",
    "txt": "txt", "md": "txt", "csv": "txt", "log": "txt", "json": "txt",
    "png": "image", "gif": "image", "jpg": "image", "jpeg": "image",
    "webp": "image", "svg": "image", "bmp": "image",
    "mp4": "video", "avi": "video", "mov": "video", "mkv": "video",
    "mp3": "audio", "wav": "audio", "m4a": "audio",
}


def _attach_type(url):
    name = url.split("?")[0].rsplit("/", 1)[-1]
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return _FILE_TYPES.get(ext, "pdf")


def _attach_anchor(text, url):
    """附件按平台原生方式打开：调 App 的 JsToJava.open_file(url, 类型)，没有桥就走默认跳转。"""
    kind = _attach_type(url)
    script = ("if(window.JsToJava&&window.JsToJava.open_file){"
              "window.JsToJava.open_file(%s,%s);return false;}" %
              (json.dumps(url), json.dumps(kind)))
    return '<a href="%s" onclick="%s">%s</a>' % (url, escape(script, quote=True), text)


def _link_repl(m):
    text, url = m.group(1), m.group(2)
    if "/mydir/files/" in url:
        return _attach_anchor(text, url)
    return '<a href="%s">%s</a>' % (url, text)


def _inline_md(line):
    line = re.sub(r"`([^`]+)`", r"<code>\1</code>", line)
    line = re.sub(r"!\[([^\]]*)\]\((https?://[^)\s]+)\)",
                  r'<img src="\2" alt="\1">', line)
    line = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", _link_repl, line)
    line = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", line)
    line = re.sub(r"__([^_]+)__", r"<strong>\1</strong>", line)
    line = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", line)
    line = re.sub(r"~~([^~]+)~~", r"<del>\1</del>", line)
    return line


def _md_html(text):
    """新建文章正文：自动按 Markdown 渲染（标题/列表/粗斜体/链接/图片/代码/引用）。"""
    raw = _fill_ip(text).replace("\r\n", "\n").replace("\r", "\n")
    out, buf, in_list = [], [], None

    def flush():
        if buf:
            out.append("<p>%s</p>" % "<br>".join(buf))
            del buf[:]

    def close_list():
        nonlocal in_list
        if in_list:
            out.append("</%s>" % in_list)
            in_list = None

    for line in raw.split("\n"):
        body = line.rstrip()
        stripped = body.strip()
        if not stripped:
            flush()
            close_list()
            continue
        if stripped.startswith("```"):
            flush()
            close_list()
            out.append("<p><code>%s</code></p>" % escape(stripped.strip("`")))
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            flush()
            close_list()
            level = len(heading.group(1))
            inner = _inline_md(escape(heading.group(2).strip()))
            out.append("<h%d>%s</h%d>" % (level, inner, level))
            continue
        if re.match(r"^(-{3,}|_{3,}|\*{3,})$", stripped):
            flush()
            close_list()
            out.append("<hr>")
            continue
        if stripped.startswith(">"):
            flush()
            close_list()
            inner = _inline_md(escape(stripped.lstrip("> ").strip()))
            out.append("<blockquote>%s</blockquote>" % inner)
            continue
        item = re.match(r"^\s*[-*+]\s+(.*)$", body)
        tag = "ul"
        if not item:
            item = re.match(r"^\s*\d+\.\s+(.*)$", body)
            tag = "ol"
        if item:
            flush()
            if in_list != tag:
                close_list()
                out.append("<%s>" % tag)
                in_list = tag
            out.append("<li>%s</li>" % _inline_md(escape(item.group(1))))
            continue
        close_list()
        buf.append(_inline_md(escape(stripped)))
    flush()
    close_list()
    return "".join(out)


def _detail_payload(s, port=8050):
    primary, alt = _link_urls(s, port)
    # 不要用 target="_blank"：App 的 WebView 未开启多窗口支持时点击会被直接忽略
    content = ('<p><a href="%s">点此进入管理页面</a></p>'
               % escape(primary))
    content += "<p>%s</p>" % escape(primary)
    if alt:
        content += "<p>备用地址（复制到浏览器打开）：%s</p>" % escape(alt)
    if s.get("content_text"):
        content += "<p>%s</p>" % escape(str(s["content_text"]))
    return _detail_body(s["ids"]["col"], s["ids"]["page"], s["page_title"], content)


def _page_param(args, body, content_type):
    """文章 ID 参数名在不同端不一致（id / pageId / page_id…），按名忽略大小写查找。"""
    names = ("id", "pageid", "page_id", "specialpageid", "articleid")
    if args:
        for key in args.keys():
            if str(key).lower() in names:
                value = _first(args.get(key))
                if value is not None:
                    return str(value)
    if body:
        text = body.decode("utf-8", "ignore")
        try:
            if "json" in (content_type or "").lower():
                doc = json.loads(text) or {}
            else:
                doc = parse_qs(text)
            if isinstance(doc, dict):
                for key, value in doc.items():
                    if str(key).lower() in names:
                        value = _first(value)
                        if value is not None:
                            return str(value)
        except Exception:
            return None
    return None


def local_response(path, args, body, content_type, port=8050):
    """命中伪造专栏/文章时直接本地应答，不回源真实平台。"""
    s = settings()
    if not s.get("enable", True):
        return None
    low = (path or "").lower()
    col_id = param("colId", args, body, content_type)
    page_id = _page_param(args, body, content_type)

    extra_col = extra_page = None
    for col in s.get("extra_cols") or []:
        if col_id == str(col["id"]):
            extra_col = col
        for pg in col["pages"]:
            if page_id == str(pg["id"]):
                extra_col, extra_page = col, pg

    # 列表：App 实际调用的是 SearchMyPagesByColIdAsync（网页端是 GetPageListAsync）
    is_list = ("searchmypagesbycolidasync" in low or "getpagelistasync" in low
               or "getpagelist" in low)
    if is_list and col_id == str(s["ids"]["col"]):
        return _list_payload(s)
    if is_list and extra_col is not None:
        items = [_item_payload(pg["id"], extra_col["id"], pg["title"])
                 for pg in extra_col["pages"]]
        return {"result": {"totalCount": len(items), "items": items},
                "success": True, "error": None}
    # 阅读计数：真实平台没有这些假文章，回源会 500（App 报 Internal Server Error）
    if "hitasync" in low and (extra_page is not None
                              or page_id == str(s["ids"]["page"])):
        return {"result": None, "success": True, "error": None}
    # 详情：不同端可能用 id / pageId 等不同参数名，只要命中伪造文章 ID 即本地应答
    if "page" in low:
        if extra_page is not None:
            return _detail_body(extra_col["id"], extra_page["id"],
                                extra_page["title"], _md_html(extra_page["content"]))
        if page_id == str(s["ids"]["page"]):
            return _detail_payload(s, port)
    return None


def patch_json(data):
    """栏目树响应末尾追加「我的 → 管理」以及新建的栏目；其余 JSON 原样返回。"""
    s = settings()
    if not s.get("enable", True) or not isinstance(data, dict):
        return data
    result = data.get("result")
    if not isinstance(result, list) or not result:
        return data
    if not all(isinstance(item, dict) and "topicId" in item and "cols" in item
               for item in result):
        return data
    result = [item for item in result if item.get("topicId") != s["ids"]["topic"]]
    cols = [{"id": s["ids"]["col"], "name": s["col_name"], "sort": 0}]
    for col in s.get("extra_cols") or []:
        cols.append({"id": col["id"], "name": col["name"], "sort": 0})
    result.append({
        "topicId": s["ids"]["topic"],
        "topicName": s["topic_name"],
        "cols": cols,
    })
    data["result"] = result
    return data
