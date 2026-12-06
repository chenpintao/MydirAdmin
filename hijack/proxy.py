# -*- coding: utf-8 -*-
"""HTTP 透明代理（80）：平台 API 透传 + 注入改写 + 凭据记录。

只处理 data/network.json 中 api_hosts 列出的域名，其余请求直接 404。
转发时按真实公网 IP 直连（Host 头保留原域名），避免本机 DNS 回环。
"""
import json
import os
import socket
import threading
import time

import requests
from flask import Flask, Response, request

from hijack import config, inject, log

HOP_BY_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade",
    "content-encoding", "content-length",
}

TOKEN_PATH = os.path.join(inject.DATA_DIR, "tokens.json")
TOKEN_MAX = 50
_token_lock = threading.Lock()


def _record_token(host, path, headers, client_ip):
    """记录带 Bearer token 的平台请求（同 token 去重，最近在前）。"""
    auth = (headers.get("Authorization") or "").strip()
    if not auth.lower().startswith("bearer "):
        return
    token = auth.split(" ", 1)[1].strip()
    if not token:
        return
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    ua = (headers.get("User-Agent") or "")[:160]
    try:
        with _token_lock:
            os.makedirs(os.path.dirname(TOKEN_PATH), exist_ok=True)
            try:
                with open(TOKEN_PATH, "r", encoding="utf-8") as f:
                    entries = json.load(f)
                if not isinstance(entries, list):
                    entries = []
            except Exception:
                entries = []
            for entry in entries:
                if entry.get("token") == token:
                    entry["last"] = now
                    entry["count"] = int(entry.get("count") or 0) + 1
                    entry["ip"] = client_ip or entry.get("ip") or ""
                    entry["path"] = path
                    entry["ua"] = ua or entry.get("ua") or ""
                    break
            else:
                entries.insert(0, {
                    "token": token, "ip": client_ip or "", "ua": ua,
                    "first": now, "last": now, "count": 1, "path": path,
                })
                del entries[TOKEN_MAX:]
            tmp = TOKEN_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(entries, f, ensure_ascii=False, indent=2)
            os.replace(tmp, TOKEN_PATH)
    except Exception:
        return


def _upstream_ips(host, port):
    """解析真实公网 IP，过滤本机回环地址。"""
    ips = []
    try:
        for item in socket.getaddrinfo(host, port, socket.AF_INET):
            ip = item[4][0]
            if ip.startswith("127."):
                continue
            if ip not in ips:
                ips.append(ip)
    except Exception:
        return []
    local = set(inject.local_ips())
    return [ip for ip in ips if ip not in local]


def _cors_headers(req):
    """本地注入应答必须带 CORS 头，否则 WebView 跨域 XHR 会被浏览器拦截（App 显示 NetworkError）。"""
    origin = (req.headers.get("Origin") or "*").strip()
    return {
        "Access-Control-Allow-Origin": origin,
        "Access-Control-Allow-Credentials": "true",
        "Access-Control-Allow-Methods": "GET,POST,PUT,PATCH,DELETE,OPTIONS",
        "Access-Control-Allow-Headers": (req.headers.get("Access-Control-Request-Headers")
                                         or "authorization,content-type,appname,appversion,"
                                            "clientcode,refreshtoken,accept,origin,x-requested-with"),
        "Access-Control-Max-Age": "3600",
        "Vary": "Origin",
    }


def create_proxy_app():
    app = Flask("mydir-proxy", static_folder=None)
    net = config.network()
    api_hosts = config.hosts("api_hosts")
    web_hosts = config.hosts("web_hosts")
    http_port = int(net.get("http_port") or 80)
    admin_port = int(net.get("admin_port") or 8050)

    def handle(path):
        host = (request.headers.get("Host") or "").split(":")[0].strip().lower()
        if host not in api_hosts and host not in web_hosts:
            log.write("HTTP", "非平台域名 %s %s%s → 404（来自 %s）" % (
                host, request.method, "/" + path, request.remote_addr))
            return Response("not found", status=404)

        if request.method == "OPTIONS":
            return Response("", status=204, headers=_cors_headers(request))

        auth = (request.headers.get("Authorization") or "").strip()
        if auth.lower().startswith("bearer "):
            log.write("HTTP", "记录凭据 来自 %s %s%s（token %s…）" % (
                request.remote_addr, request.method, "/" + path,
                auth.split(" ", 1)[1].strip()[:12]))
        _record_token(host, "/" + path, request.headers, request.remote_addr)

        body = request.get_data(cache=True)
        local = None
        if host in api_hosts:
            local = inject.local_response("/" + path, request.args, body,
                                          request.headers.get("Content-Type", ""),
                                          admin_port)
        if local is not None:
            log.write("HTTP", "本地注入应答 %s（来自 %s）" % ("/" + path, request.remote_addr))
            out = Response(json.dumps(local, ensure_ascii=False), status=200)
            out.headers["Content-Type"] = "application/json; charset=utf-8"
            out.headers["Cache-Control"] = "no-store"
            for key, value in _cors_headers(request).items():
                out.headers[key] = value
            return out

        ips = _upstream_ips(host, http_port)
        if not ips:
            log.error("HTTP", "上游解析失败 %s（%s）" % (host, "/" + path))
            return Response("upstream resolve failed", status=502)

        url = "http://%s/%s" % (ips[0], path)
        if request.query_string:
            url += "?" + request.query_string.decode("latin1")
        headers = {k: v for k, v in request.headers.items()
                   if k.lower() in ("authorization", "appname", "appversion",
                                    "clientcode", "content-type", "accept",
                                    "accept-language", "user-agent", "referer",
                                    "origin", "cookie", "refreshtoken")}
        headers["Host"] = host
        try:
            resp = requests.request(method=request.method, url=url,
                                    headers=headers, data=body,
                                    allow_redirects=False, timeout=(10, 25),
                                    stream=True, verify=False)
        except Exception as e:
            log.error("HTTP", "转发失败 %s%s" % (host, "/" + path), e)
            return Response("proxy error: %s" % e, status=502)

        try:
            content = resp.content
        except requests.RequestException as e:
            log.error("HTTP", "读取上游响应失败 %s%s" % (host, "/" + path), e)
            return Response("upstream response failed", status=502)
        finally:
            resp.close()
        if host in api_hosts and "json" in (resp.headers.get("content-type") or "").lower():
            try:
                doc = json.loads(content.decode("utf-8", "replace"))
                doc = inject.patch_json(doc)
                content = json.dumps(doc, ensure_ascii=False).encode("utf-8")
            except Exception as e:
                log.error("HTTP", "接口改写失败 %s" % ("/" + path,), e)
        log.write("HTTP", "透传 %s%s → %s（%d 字节，来自 %s）" % (
            host, "/" + path, resp.status_code, len(content), request.remote_addr))

        out_headers = [(k, v) for k, v in resp.raw.headers.items()
                       if k.lower() not in HOP_BY_HOP
                       and k.lower() not in ("content-security-policy",
                                             "content-security-policy-report-only",
                                             "x-frame-options")]
        return Response(content, status=resp.status_code, headers=out_headers)

    methods = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"]
    app.add_url_rule("/", "proxy_root", lambda: handle(""), methods=methods)
    app.add_url_rule("/<path:path>", "proxy_path", handle, methods=methods)
    return app
