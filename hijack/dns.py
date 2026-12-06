# -*- coding: utf-8 -*-
"""UDP 53 DNS 劫持：命中名单返回本机 IP，其余转发上游。

热点模式精确绑定热点网卡（压过 Windows ICS 的通配占用）；
没有热点网卡时回退 0.0.0.0（局域网模式）。
所有收包 / 命中 / 转发 / 异常都写入运行日志（logs/mydir.log，8050 页面可看）。
"""
import queue
import os
import socket
import threading
import time

from hijack import config, inject, log

CACHE_TTL = 30
QUEUE_MAX = 256

# 运行状态（/api/status 直接暴露，用于确认“线程是否还活着、有没有收到报文”）
STATE = {
    "bound": "",
    "running": False,
    "alive": False,
    "queries": 0,
    "hijacked": 0,
    "last_domain": "",
    "last_from": "",
    "last_time": "",
}


class DNSQuery:
    def __init__(self, data):
        self.data = data
        self.domain = ""
        self.qtype = None
        self.question_end = None
        if len(data) < 13 or data[2] & 0x80 or (data[2] >> 3) & 15 != 0 or data[4:6] != b"\x00\x01":
            return
        pos = 12
        labels = []
        while pos < len(data):
            length = data[pos]
            if length == 0:
                break
            if length > 63 or pos + 1 + length > len(data):
                self.domain = ""
                return
            labels.append(data[pos + 1:pos + 1 + length].decode("ascii", "ignore"))
            pos += length + 1
        if pos >= len(data) or pos + 5 > len(data):
            return
        self.qtype = int.from_bytes(data[pos + 1:pos + 3], "big")
        if data[pos + 3:pos + 5] != b"\x00\x01":
            return
        self.question_end = pos + 5
        self.domain = ".".join(labels)

    def build_response(self, ip):
        is_a = self.qtype == 1
        pkt = self.data[:2] + bytes([0x84 | (self.data[2] & 1), 0x80])
        pkt += b"\x00\x01" + (b"\x00\x01" if is_a else b"\x00\x00")
        pkt += b"\x00\x00\x00\x00" + self.data[12:self.question_end]
        if is_a:
            pkt += b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x05\x00\x04"
            pkt += bytes(int(x) for x in ip.split("."))
        return pkt


class DNSThread(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.running = False
        self.sock = None
        self.queue = queue.Queue(maxsize=QUEUE_MAX)
        self.worker = threading.Thread(target=self.worker_loop, daemon=True)
        self.send_lock = threading.Lock()
        self.cache = {}
        self.cache_lock = threading.Lock()
        self.bound = ""
        self.ready = threading.Event()
        self.start_error = None

    def send_reply(self, data, addr):
        with self.send_lock:
            if self.sock:
                self.sock.sendto(data, addr)

    def worker_loop(self):
        """单线程顺序处理查询：DNS 报文小、频率低，队列即可，避免线程池异常。"""
        while True:
            item = self.queue.get()
            if item is None:
                break
            data, addr = item
            try:
                self.handle_query(data, addr)
            except Exception as e:
                log.error("DNS", "处理查询异常（来自 %s）" % (addr[0],), e)

    def handle_query(self, data, addr):
        STATE["queries"] += 1
        STATE["last_from"] = addr[0]
        STATE["last_time"] = time.strftime("%H:%M:%S")
        query = DNSQuery(data)
        domain = query.domain.strip(".").lower()
        STATE["last_domain"] = domain
        if not domain:
            log.warn("DNS", "无法解析查询域名（来自 %s，%d 字节）" % (addr[0], len(data)))
            return
        if domain in config.hosts("hijack_hosts"):
            ip = inject.answer_ip()
            self.send_reply(query.build_response(ip), addr)
            STATE["hijacked"] += 1
            log.write("DNS", "命中劫持 %s → %s（来自 %s）" % (domain, ip, addr[0]))
            return

        key = data[2:] if len(data) >= 12 else data
        now = time.time()
        with self.cache_lock:
            hit = self.cache.get(key)
            if hit and hit[0] > now:
                self.send_reply(data[:2] + hit[1], addr)
                return
            if hit:
                self.cache.pop(key, None)

        for upstream in config.network().get("dns_upstreams") or ["223.5.5.5"]:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.settimeout(1.2)
                sock.sendto(data, (upstream, 53))
                resp, source = sock.recvfrom(4096)
                if source[0] != upstream or source[1] != 53 or len(resp) < 12 or resp[:2] != data[:2] or not (resp[2] & 0x80):
                    continue
                if len(resp) >= 12:
                    with self.cache_lock:
                        if len(self.cache) >= 2048:
                            self.cache.clear()
                        self.cache[key] = (now + CACHE_TTL, resp[2:])
                self.send_reply(resp, addr)
                return
            except Exception:
                continue
            finally:
                sock.close()
        log.warn("DNS", "上游全部失败 %s（来自 %s）" % (domain, addr[0]))

    def run(self):
        try:
            self._run()
        except Exception as e:
            self.start_error = str(e)
            log.error("DNS", "DNS 服务异常退出", e)
        finally:
            self.running = False
            STATE.update(running=False, alive=False)
            self.ready.set()
            if self.sock:
                self.sock.close()

    def _run(self):
        port = int(config.network().get("dns_port") or 53)
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock = sock
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        except OSError:
            pass
        bound = None
        # 热点模式：精确绑定热点网卡 IP（唯一能压过 ICS 通配占用的方式），
        # 热点网卡刚起来时可能尚未就绪，最多重试 6 次；
        # 没有热点网卡说明是局域网模式，立即通配绑定，不做无谓等待。
        for _ in range(6 if _hotspot_ip() else 1):
            ip = _hotspot_ip()
            if not ip:
                break
            try:
                sock.bind((ip, port))
                bound = ip
                break
            except OSError as e:
                log.warn("DNS", "绑定 %s:%d 失败：%s" % (ip, port, e))
                time.sleep(2)
        if not bound:
            try:
                sock.bind(("0.0.0.0", port))
                bound = "0.0.0.0"
            except OSError as e:
                log.error("DNS", "绑定 0.0.0.0:%d 失败" % port, e)
        if not bound:
            log.error("DNS", "绑定 %d 端口失败（被占用或无可用网卡，需要管理员权限）" % port)
            self.start_error = "无法绑定 DNS 端口 %d，请检查端口占用和权限" % port
            sock.close()
            return
        self.sock = sock
        self.sock.settimeout(2)
        self.running = True
        self.bound = bound
        self.worker.start()
        STATE.update(bound=bound, running=True, alive=True,
                     last_time="", last_domain="", last_from="")
        self.ready.set()
        hijacked = ",".join(sorted(config.hosts("hijack_hosts"))) or "(空)"
        log.write("DNS", "已启动 %s:%d（%r），劫持域名 %s → %s" % (
            bound, port, sock.getsockname(), hijacked, inject.answer_ip()))
        idle = 0
        while self.running:
            try:
                data, addr = self.sock.recvfrom(1024)
            except socket.timeout:
                idle += 1
                # 每 30 秒打一次心跳：证明线程仍在收包（热点连了却收不到时靠它判断）
                if idle % 15 == 0:
                    log.write("DNS", "心跳：已运行，30 秒内未收到 DNS 报文（绑定 %s:%d）"
                              % (bound, port))
                continue
            except OSError as e:
                # Windows 下 UDP 收到 ICMP 不可达会抛 10054，不能因此退出整个线程
                log.warn("DNS", "收包异常（继续运行）：%s" % e)
                if not self.running:
                    break
                continue
            idle = 0
            if len(data) < 12:
                log.warn("DNS", "丢弃短报文 %d 字节 from=%s" % (len(data), addr))
                continue
            try:
                self.queue.put_nowait((data, addr))
            except queue.Full:
                log.warn("DNS", "处理队列已满，丢弃来自 %s 的查询" % (addr[0],))
        STATE["running"] = False
        STATE["alive"] = False
        log.write("DNS", "收包循环结束（绑定 %s:%d）" % (bound, port))

    def stop(self):
        self.running = False
        try:
            if self.sock:
                self.sock.close()
        except Exception:
            pass
        try:
            self.queue.put_nowait(None)
        except Exception:
            pass


def _hotspot_ip():
    if os.environ.get("MYDIR_NETWORK_MODE", "").lower() == "lan":
        return ""
    for ip in inject.local_ips():
        if ip.startswith(inject.HOTSPOT_PREFIXES):
            return ip
    return ""

