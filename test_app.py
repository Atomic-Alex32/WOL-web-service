import tempfile
import unittest
from unittest.mock import patch
import socket
import sqlite3
import app


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = patch.object(app, "DB", tmp.name + "/test.db")
        db.start()
        self.addCleanup(db.stop)
        app.initialize()
        self.path = "/api/devices"
        self.d = dict(name="Desk", mac="001122334455")

    def test_mac(self):
        for mac in ["001122334455","0011.2233.4455","00-11-22-33-44-55"]:
            self.assertEqual(app.normalize(mac),"00:11:22:33:44:55")
        for mac in ["000000000000","ff:ff:ff:ff:ff:ff","bad","00:11-22:33:44:55","00112233445X"]:
            with self.assertRaises(ValueError):
                app.normalize(mac)

    def test_packet(self):
        expected = b'\xff'*6 + bytes(range(0,86,17))*16
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as receiver:
            receiver.bind(("127.0.0.1",0))
            receiver.settimeout(2)
            with patch.object(app,"BROADCAST","127.0.0.1"), patch.object(app,"PORT",receiver.getsockname()[1]):
                app.wake(self.d["mac"])
            self.assertEqual(receiver.recv(200),expected)

    def test_management(self):
        app.api("POST",self.path,self.d)
        with self.assertRaises(sqlite3.IntegrityError):
            app.api("POST",self.path,dict(self.d,mac="0011.2233.4455"))
        with self.assertRaises(ValueError):
            app.api("POST",self.path,dict(self.d,ip="invalid"))
        app.api("PUT",self.path+"/1",dict(self.d,name="Office"))
        app.initialize()
        self.assertEqual(app.api("GET",self.path,{})[0]["name"],"Office")
        app.api("DELETE",self.path+"/1",{})
        self.assertEqual(app.api("GET",self.path,{}),[])

    def test_scan(self):
        app.api("POST",self.path,self.d)
        row = dict(mac=app.normalize(self.d["mac"]),name="dns",ip="192.168.1.5")
        with patch.object(app,"discover",return_value=[row]):
            app.api("POST","/api/scan",{})
        d = app.api("GET",self.path,{})[0]
        self.assertEqual((d["name"],d["ip"]),("Desk",row["ip"]))

    def test_http(self):
        import threading
        import urllib.request as http
        import json
        with app.ThreadingHTTPServer(("127.0.0.1",0), app.Handler) as server:
            worker = threading.Thread(target=server.serve_forever,daemon=True)
            worker.start()
            def fetch(path, method="GET"):
                req = http.Request("http://127.0.0.1:%d/" % server.server_port + path,
                    None if method == "GET" else json.dumps(self.d).encode(),
                    {"X-WOL":"1","Content-Type":"application/json"},method=method)
                with http.urlopen(req,timeout=3) as response:
                    return response.read()
            try:
                for path in ["","style.css","app.js","health"]:
                    self.assertTrue(fetch(path))
                fetch("api/devices","POST")
                self.d["name"] = "Study"
                fetch("api/devices/1","PUT")
                self.assertEqual(json.loads(fetch("api/devices"))[0]["name"],"Study")
                with patch.object(app,"wake") as send:
                    fetch("api/devices/1/wake","POST")
                    send.assert_called_once_with("00:11:22:33:44:55")
                fetch("api/devices/1","DELETE")
                self.assertEqual(json.loads(fetch("api/devices")),[])
            finally:
                server.shutdown()
                worker.join()
