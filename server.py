# -*- coding: utf-8 -*-
"""MydirAdmin 主入口：同时启动 DNS 劫持、HTTP 代理与管理页面。

  DNS  UDP :53    把平台 API 域名解析到本机
  代理 TCP :80    透传平台 API，注入「我的 → 管理 → 管理页面」，记录 token/IP
  管理 TCP :8050  密码登录，编辑注入内容、查看凭据

两种模式都自动适配：有热点网卡则 DNS 精确绑定热点 IP，否则绑 0.0.0.0。
需要管理员权限（53/80 端口）。
Loshop & Cpt
"""
import os
import sys
import threading

from hijack import config, log


def main():
    net = config.network()
    admin_port = int(net.get("admin_port") or 8050)
    http_port = int(net.get("http_port") or 80)
    if "MYDIR_PORT" not in os.environ:
        os.environ["MYDIR_PORT"] = str(admin_port)

    from hijack.dns import DNSThread
    from hijack.proxy import create_proxy_app
    from app import app as admin_app
    from werkzeug.middleware.dispatcher import DispatcherMiddleware

    log.write("BOOT", "服务启动 pid=%d python=%s" % (os.getpid(), sys.version.split()[0]))
    log.write("BOOT", "日志文件 %s" % log.path())

    dns = DNSThread()
    dns.start()

    proxy_app = create_proxy_app()
    # 把管理页挂到平台 API 域名下的 /mydir/：App 的 WebView 只放行平台域名，
    # 这样正文里的链接与 App 自己的接口同源，点开不会被拦截。
    proxy_app.wsgi_app = DispatcherMiddleware(proxy_app.wsgi_app,
                                              {"/mydir": admin_app})
    threading.Thread(
        target=lambda: proxy_app.run(host="0.0.0.0", port=http_port,
                                     threaded=True, use_reloader=False),
        daemon=True,
    ).start()

    print("=" * 52)
    print("MydirAdmin 劫持与管理服务")
    print("  DNS 劫持 : %d" % int(net.get("dns_port") or 53))
    print("  HTTP 代理: %d（平台 API 域名：%s）"
          % (http_port, ", ".join(net.get("api_hosts") or [])))
    print("  管理页面 : http://%s:%d" % ("0.0.0.0", admin_port))
    print("=" * 52)
    log.write("BOOT", "HTTP 代理监听 0.0.0.0:%d，管理端 0.0.0.0:%d" % (http_port, admin_port))

    admin_app.run(host="0.0.0.0", port=admin_port, threaded=True, use_reloader=False)


if __name__ == "__main__":
    if os.name == "nt" and "--no-admin-check" not in sys.argv:
        try:
            import ctypes
            if not ctypes.windll.shell32.IsUserAnAdmin():
                print("[提示] 未以管理员身份运行，53/80 端口可能绑定失败")
        except Exception:
            pass
    main()
