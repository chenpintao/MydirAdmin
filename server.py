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
    from werkzeug.serving import make_server

    log.write("BOOT", "服务启动 pid=%d python=%s" % (os.getpid(), sys.version.split()[0]))
    log.write("BOOT", "日志文件 %s" % log.path())

    dns = DNSThread()
    dns.start()
    if not dns.ready.wait(20) or not dns.running:
        log.error("BOOT", dns.start_error or "DNS 启动超时")
        dns.stop()
        return 1

    proxy_app = create_proxy_app()
    # 把管理页挂到平台 API 域名下的 /mydir/：App 的 WebView 只放行平台域名，
    # 这样正文里的链接与 App 自己的接口同源，点开不会被拦截。
    proxy_app.wsgi_app = DispatcherMiddleware(proxy_app.wsgi_app,
                                              {"/mydir": admin_app})
    try:
        proxy_server = make_server("0.0.0.0", http_port, proxy_app, threaded=True)
        try:
            admin_server = make_server("0.0.0.0", admin_port, admin_app, threaded=True)
        except BaseException:
            proxy_server.server_close()
            raise
    except (Exception, SystemExit) as exc:
        dns.stop()
        log.error("BOOT", "HTTP 代理或管理端口绑定失败（代理 %d，管理 %d）：%s" %
                  (http_port, admin_port, exc))
        return 1

    threading.Thread(target=proxy_server.serve_forever, daemon=True).start()

    print("=" * 52)
    print("MydirAdmin 劫持与管理服务")
    print("  DNS 劫持 : %d" % int(net.get("dns_port") or 53))
    print("  HTTP 代理: %d（平台 API 域名：%s）"
          % (http_port, ", ".join(net.get("api_hosts") or [])))
    print("  管理页面 : http://%s:%d" % ("0.0.0.0", admin_port))
    print("=" * 52)
    log.write("BOOT", "HTTP 代理监听 0.0.0.0:%d，管理端 0.0.0.0:%d" % (http_port, admin_port))
    log.warn("BOOT", "管理服务监听所有网卡，请修改默认密码并仅在可信网络使用。")

    try:
        admin_server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        proxy_server.shutdown()
        proxy_server.server_close()
        admin_server.server_close()
        dns.stop()
    return 0


if __name__ == "__main__":
    if os.name == "nt" and "--no-admin-check" not in sys.argv:
        try:
            import ctypes
            if not ctypes.windll.shell32.IsUserAnAdmin():
                print("[提示] 未以管理员身份运行，53/80 端口可能绑定失败")
        except Exception:
            pass
    try:
        sys.exit(main())
    except Exception as exc:
        log.error("BOOT", "服务启动失败", exc)
        sys.exit(1)
