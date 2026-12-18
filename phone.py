"""One temporary LAN receiver. The desktop service stays on loopback."""
import base64
import io
import ipaddress
import os
import subprocess
import secrets
import shutil
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote
from uuid import uuid4

import qrcode
from qrcode.image.svg import SvgPathImage
from fastapi import HTTPException

session = None
lock = threading.Lock()
networks = [ipaddress.ip_network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")]


def addresses():
    if os.name != "nt":
        ips = socket.gethostbyname_ex(socket.gethostname())[2]
        return {ip: "局域网" for ip in sorted(set(ips))
                if any(ipaddress.ip_address(ip) in n for n in networks)}

    # Use the physical adapter index, independent of localized or renamed interfaces.
    command = """
    $ErrorActionPreference = 'Stop'
    $physical = @{}
    Get-NetAdapter -Physical | Where-Object Status -eq Up | ForEach-Object {
        $physical[[int]$_.ifIndex] = [int]$_.InterfaceType
    }
    foreach ($nic in [Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()) {
        if (!$nic.Supports('IPv4')) { continue }
        $props = $nic.GetIPProperties()
        $type = $physical[$props.GetIPv4Properties().Index]
        if ($type -notin 6,71) { continue }
        foreach ($addr in $props.UnicastAddresses) {
            if ($addr.Address.AddressFamily -eq 'InterNetwork') {
                "$type $($addr.Address)"
            }
        }
    }
    """
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        result = subprocess.run(
            [str(shell), "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True, timeout=15, check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise HTTPException(409, "无法读取网卡信息，请检查网络后重试") from exc
    labels = {"71": "Wi-Fi", "6": "有线网络"}
    found = {}
    for line in result.stdout.decode("ascii", errors="ignore").splitlines():
        kind, _, ip = line.strip().partition(" ")
        if kind not in labels:
            continue
        try:
            address = ipaddress.IPv4Address(ip)
        except ValueError:
            continue
        if any(address in network for network in networks):
            found[ip] = labels[kind]
    return dict(sorted(found.items(), key=lambda item: (item[1] != "Wi-Fi", item[0])))


class Receiver(ThreadingHTTPServer):
    def __init__(self, ip, backend):
        self.backend = backend
        self.token = secrets.token_urlsafe(32)
        self.closed = threading.Event()
        self.gate = threading.Lock()
        self.connection = None
        self.items = []
        self.status = {}
        self.deadline = time.monotonic()+900
        super().__init__((ip,0), Handler)
        self.url = "http://%s:%d" % self.server_address

    def start(self):
        self.upload_url = self.url + "/#" + self.token
        image = qrcode.make(self.upload_url, image_factory=SvgPathImage)
        stream = io.BytesIO()
        image.save(stream)
        self.qr = "data:image/svg+xml;base64,"+base64.b64encode(stream.getvalue()).decode()
        threading.Thread(target=self.serve_forever, args=(.1,), daemon=True).start()

    def stop(self):
        self.closed.set()
        conn = self.connection
        if conn:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.shutdown()
        self.server_close()
        with self.gate:
            pass


class Handler(BaseHTTPRequestHandler):
    timeout = 30

    def log_message(self, *args):
        pass

    def reply(self, status, text, kind="text/plain"):
        data = text.encode()
        self.send_response(status)
        self.send_header("Content-Type", kind+"; charset=utf-8")
        self.send_header("Cache-Control","no-store")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Length",str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path != "/":
            return self.reply(404,"")
        self.reply(200,Path(__file__).with_name("phone.html").read_text("utf8"),"text/html")

    def do_POST(self):
        s = self.server
        if (self.path != "/send" or s.closed.is_set() or time.monotonic()>s.deadline
            or self.headers.get("Origin",s.url)!=s.url
            or not secrets.compare_digest(self.headers.get("Authorization","").encode(),("Bearer "+s.token).encode())):
            return self.reply(403,"请重新扫码")
        if not s.gate.acquire(False):
            return self.reply(409,"正在接收其他文件")
        try:
            s.connection = self.connection
            self.receive(s)
        except (OSError,ValueError,HTTPException) as exc:
            msg = exc.detail if isinstance(exc,HTTPException) else "传输中断或磁盘空间不足"
            s.status = dict(error=msg)
            try:
                self.reply(400,msg)
            except OSError:
                pass
        finally:
            s.connection = None
            s.gate.release()

    def receive(self,s):
        backend = s.backend
        name = Path(unquote(self.headers.get("X-Name","")).replace("\\","/")).name
        size = int(self.headers.get("Content-Length","0"))
        if size<=0 or len(name)>255 or not name.isprintable():
            raise ValueError()
        backend.validate_media(name,size)
        if shutil.disk_usage(backend.STORE).free < size+100_000_000:
            raise ValueError()
        key = uuid4().hex
        folder = backend.STORE/key
        folder.mkdir()
        path = folder/("source"+Path(name).suffix.lower())
        start = time.monotonic()
        done = 0
        try:
            with path.open("xb") as out:
                while done<size:
                    if s.closed.is_set():
                        raise ConnectionAbortedError()
                    block = self.rfile.read(min(size-done,1024*1024))
                    if not block:
                        raise ConnectionAbortedError()
                    out.write(block)
                    done += len(block)
                    s.status = dict(name=name,done=done,total=size,speed=done/max(.001,time.monotonic()-start))
            if s.closed.is_set():
                raise ConnectionAbortedError()
            s.status = dict(name=name,extracting=True)
            backend.register_file(path,key,name)
        except Exception:
            shutil.rmtree(folder,ignore_errors=True)
            raise
        s.items.append(key)
        s.status = dict(name=name,finished=True)
        self.reply(200,"导入完成")


def close():
    global session
    with lock:
        if session:
            session.stop()
            session = None


def connect(ip,backend):
    global session
    with lock:
        labels = addresses()
        ips = list(labels)
        if not ips:
            raise HTTPException(409,"未检测到可用的局域网地址，请连接 Wi-Fi 或有线网络")
        if ip and ip not in ips:
            raise HTTPException(400,"请选择本机局域网地址")
        if session:
            if session.gate.locked():
                raise HTTPException(409,"正在接收文件")
            session.stop()
            session = None
        try:
            receiver = Receiver(ip or ips[0],backend)
            receiver.start()
        except OSError as exc:
            raise HTTPException(409,"无法开启接收，请检查网络") from exc
        session = receiver
        return dict(qr=session.qr,uploadUrl=session.upload_url,ips=ips,labels=labels,ip=session.server_address[0])
