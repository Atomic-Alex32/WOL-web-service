import ipaddress as ip
import json
import os
import re
import socket
import sqlite3
import subprocess
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DB = os.getenv("DATABASE", "devices.db")
BROADCAST = str(ip.IPv4Address(os.getenv("BROADCAST", "255.255.255.255")))
PORT = int(os.getenv("WOL_PORT", "9"))
if not 1 <= PORT <= 65535:
    raise ValueError("Invalid WOL_PORT")
SUBNET = os.getenv("SUBNET", "")
lock = threading.Lock()
observed = None


def normalize(value):
    s = value.strip().upper()
    if not re.fullmatch(r"[0-9A-F]{12}|(?:[0-9A-F]{4}\.){2}[0-9A-F]{4}|[0-9A-F]{2}([:-])[0-9A-F]{2}(?:\1[0-9A-F]{2}){4}", s):
        raise ValueError("Enter a valid six-byte MAC address.")
    raw = bytes.fromhex(re.sub("[:.-]", "", s))
    if not any(raw) or raw[0] & 1:
        raise ValueError("Use an individual device MAC address.")
    return raw.hex(":").upper()


def packet(mac):
    return b"\xff" * 6 + bytes.fromhex(normalize(mac).replace(":", "")) * 16


def wake(mac):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet(mac), (BROADCAST, PORT))


def initialize():
    with closing(sqlite3.connect(DB)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS devices (
          id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
          mac TEXT UNIQUE NOT NULL, ip TEXT NOT NULL)""")


def fields(data):
    if not isinstance(data, dict) or not {"name","mac"} <= data.keys() <= {"name","mac","ip"} or any(
            not isinstance(v, str) or not v.isprintable() for v in data.values()):
        raise ValueError("Invalid device fields.")
    name = data["name"].strip()
    if not 1 <= len(name) <= 80:
        raise ValueError("Enter a name of 1–80 characters.")
    addr = data.get("ip", "").strip()
    if addr:
        try:
            addr = str(ip.IPv4Address(addr))
        except ValueError:
            raise ValueError("Enter a valid IPv4 address.")
    return name, normalize(data["mac"]), addr


def network():
    interfaces = json.loads(subprocess.check_output(
        ["ip","-j","-4","addr","show","up","scope","global"], timeout=3))
    links = [(i["ifname"], ip.IPv4Interface(f"{a['local']}/{a['prefixlen']}"))
             for i in interfaces if "BROADCAST" in i["flags"] for a in i["addr_info"]]
    if SUBNET:
        net = ip.IPv4Network(SUBNET)
        links = [(dev,a) for dev,a in links if net.subnet_of(a.network)]
    else:
        links = [(dev,a) for dev,a in links if not dev.startswith(("docker","br-","veth"))]
    if len(links) != 1:
        raise ValueError("Set SUBNET to a single directly connected LAN in .env.")
    dev, local = links[0]
    net = ip.IPv4Network(SUBNET) if SUBNET else local.network
    if not 24 <= net.prefixlen <= 30:
        raise ValueError("Set SUBNET to a /24 through /30 on your LAN.")
    return dev, net, local.ip


def ping(target):
    dev, addr = target
    result = subprocess.run(["ping","-n","-I",dev,"-c","1","-W","1",addr],
                            capture_output=True, timeout=4)
    if result.returncode > 1:
        raise ValueError("Ping failed. Check interface and ping_group_range.")
    return addr if result.returncode == 0 else None


def hostname(addr):
    try:
        result = subprocess.run(["getent","hosts",addr], capture_output=True,
                                text=True, timeout=1)
        name = result.stdout.split()[1].rstrip(".")
        if re.fullmatch(r"[\w.-]{1,80}", name) and name != addr:
            return name
    except (IndexError, UnicodeError, subprocess.TimeoutExpired):
        pass
    return ""


def discover():
    dev, net, own = network()
    with ThreadPoolExecutor(32) as pool:
        replies = set(pool.map(ping, [(dev,str(a)) for a in net.hosts() if a != own]))
    neighbors = json.loads(subprocess.check_output(
        ["ip","-j","-4","neigh","show","dev",dev], timeout=3))
    found = {}
    for row in neighbors:
        addr = row["dst"]
        if ip.IPv4Address(addr) not in net or (
                addr not in replies and "REACHABLE" not in row.get("state", [])):
            continue
        try:
            mac = normalize(row.get("lladdr",""))
        except ValueError:
            continue
        found[mac] = addr
    with ThreadPoolExecutor(16) as pool:
        return [dict(mac=m, ip=a, name=n) for (m,a),n in
                zip(found.items(),pool.map(hostname,found.values()))]


def api(method, path, data):
    global observed
    with closing(sqlite3.connect(DB)) as db, db:
        db.row_factory = sqlite3.Row
        if path == "/health" and method == "GET":
            db.execute("SELECT id FROM devices LIMIT 1")
            return {"ok": True}
        if path == "/api/scan" and method == "POST":
            if not lock.acquire(False):
                raise ValueError("A scan is already running.")
            try:
                rows = discover()
                db.executemany("UPDATE devices SET ip=:ip WHERE mac=:mac", rows)
                observed = {r["mac"]: time.time() for r in rows}
                return rows
            finally:
                lock.release()
        if path == "/api/devices":
            if method == "GET":
                seen = observed
                return [dict(r, seen=None if seen is None else seen.get(r["mac"], 0)) for r in
                        db.execute("SELECT * FROM devices ORDER BY name COLLATE NOCASE")]
            if method == "POST":
                db.execute("INSERT INTO devices(name,mac,ip) VALUES(?,?,?)", fields(data))
                return {"ok": True}
        match = re.fullmatch(r"/api/devices/([1-9][0-9]{0,17})(/wake)?", path)
        if match:
            key, action = match.groups()
            if action and method == "POST":
                row = db.execute("SELECT mac FROM devices WHERE id=?", (key,)).fetchone()
                if row:
                    wake(row["mac"])
                    return {"sent": True}
            elif not action and method == "DELETE":
                if db.execute("DELETE FROM devices WHERE id=?", (key,)).rowcount:
                    return {"ok": True}
            elif not action and method == "PUT":
                if db.execute("UPDATE devices SET name=?,mac=?,ip=? WHERE id=?",
                              (*fields(data),key)).rowcount:
                    return {"ok": True}
        raise LookupError()


assets = {"/": ("index.html","text/html"), "/style.css": ("style.css","text/css"),
          "/app.js": ("app.js","text/javascript")}


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def handle_request(self):
        path = self.path.split("?")[0]
        status, mime = 200, "application/json"
        try:
            if self.command == "GET" and path in assets:
                file, mime = assets[path]
                out = (Path(__file__).parent / "static" / file).read_bytes()
            else:
                data = {}
                if self.command != "GET":
                    if self.headers.get("X-WOL") != "1" or self.headers.get_content_type() != "application/json":
                        raise ValueError("Expected JSON and X-WOL header.")
                    length = int(self.headers.get("Content-Length","0"))
                    if not 0 < length <= 4096:
                        raise ValueError("Invalid request size.")
                    data = json.loads(self.rfile.read(length).decode())
                    if not isinstance(data, dict):
                        raise ValueError("Expected JSON object.")
                out = api(self.command, path, data)
        except sqlite3.IntegrityError:
            status, out = 409, {"error":"That MAC address is already saved."}
        except ValueError as exc:
            status, out = 400, {"error":str(exc)}
        except LookupError:
            status, out = 404, {"error":"Device or route not found."}
        except Exception:
            traceback.print_exc()
            status, out = 500, {"error":"Request failed. Check the service logs."}
        if mime == "application/json":
            out = json.dumps(out).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(out)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(out)

    do_GET = do_POST = do_PUT = do_DELETE = handle_request


if __name__ == "__main__":
    initialize()
    ThreadingHTTPServer((os.getenv("BIND","0.0.0.0"), int(os.getenv("HTTP_PORT","8080"))),
                        Handler).serve_forever()
