"""Testes ASGI sem servidor externo, sem .env e com PostgreSQL temporário."""
import asyncio
import os
import importlib.util
import json
import shutil
import subprocess
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie
from pathlib import Path
from unittest.mock import patch

import migrate
import storage


def stop_edge(process):
    # Apenas o handle retornado pelo Popen desta suíte, com perfil temporário.
    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=45)
    except subprocess.TimeoutExpired:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=15)
    time.sleep(1)  # O Edge ainda pode estar liberando arquivos do perfil.


def isolated_database():
    url = os.environ["MAURO_TEST_URL"]
    if not url.startswith("postgresql://fixture:") or "@127.0.0.1:" not in url or not url.endswith("/fixture"):
        raise RuntimeError("Execute run_tests.py")
    return storage.factory(url, False)


def remigrate():
    migrate.migrate(isolated_database())


class LoginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        root = Path(temp.name)
        for folder in ("backend", "css", "js", "imgs"):
            (root / folder).mkdir()
        cls.source = root / "backend" / "main.py"
        shutil.copyfile(Path(__file__).with_name("main.py"), cls.source)
        remigrate()
        cls.load_app()
        cls.password_hash = cls.module.HASHER.hash("senha-de-teste")

    @classmethod
    def load_app(cls):
        spec = importlib.util.spec_from_file_location("isolated_main", cls.source)
        cls.module = importlib.util.module_from_spec(spec)
        with patch("dotenv.load_dotenv"), patch("storage.factory", return_value=isolated_database()):
            spec.loader.exec_module(cls.module)

    def setUp(self):
        self.now = datetime(2030, 1, 1, tzinfo=timezone.utc)
        self.module.utc_now = lambda: self.now
        with self.module.database() as db:
            db.execute("DELETE FROM login_failures")
            db.execute("DELETE FROM login_sessions")
            db.execute("INSERT INTO admins(username, password_hash) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                       ("Admin", self.password_hash))

    def call(self, route, body=None, ip="192.0.2.1", headers=None, method=None):
        route, _, query = route.partition("?")
        raw = json.dumps(body).encode() if body else b""
        fields = {"content-type": "application/json", **(headers or {})}
        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "method": method or ("GET" if route == "session" else "POST"),
            "scheme": "https", "path": route if route.startswith("/") else "/api/admin/" + route, "query_string": query.encode(),
            "client": (ip, 1234), "server": ("localhost", 443),
            "headers": [(k.encode(), v.encode()) for k, v in fields.items()]
        }
        events = []

        async def receive():
            return {"type": "http.request", "body": raw}

        async def send(event):
            events.append(event)

        asyncio.run(self.module.app(scope, receive, send))
        start = events[0]
        return (start["status"], dict(start["headers"]),
                json.loads(b"".join(e["body"] for e in events[1:])))

    def login(self, user="Admin", password="incorreta", **kwargs):
        return self.call("login", {"username": user, "password": password}, **kwargs)

    def block(self):
        for _ in range(5):
            self.assertEqual(self.login()[0], 401)

    def test_valid(self):
        status, headers, body = self.login(password="senha-de-teste")
        self.assertEqual(status, 200)
        self.assertEqual(body["username"], "Admin")
        self.assertTrue(body["csrf_token"])
        self.assertIn(b"set-cookie", headers)

    def test_invalid_generic(self):
        invalid = self.login()
        self.assertEqual(invalid[0], 401)
        self.assertEqual(invalid[2], self.login("ausente")[2])

    def test_limit(self):
        self.block()
        status, headers, _ = self.login(password="senha-de-teste")
        self.assertEqual(status, 429)
        self.assertEqual(headers[b"retry-after"], b"900")

    def test_expiry_no_extension(self):
        self.block()
        self.now += timedelta(seconds=899)
        self.assertEqual(self.login()[1][b"retry-after"], b"1")
        self.now += timedelta(seconds=1)
        self.assertEqual(self.login(password="senha-de-teste")[0], 200)
        with self.module.database() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM login_failures").fetchone()["count"], 0)

    def test_sliding_window(self):
        self.login()
        self.now += timedelta(seconds=890)
        for _ in range(3):
            self.assertEqual(self.login()[0], 401)
        self.now += timedelta(seconds=11)
        self.assertEqual(self.login()[0], 401)
        self.assertEqual(self.login()[0], 401)
        self.now += timedelta(seconds=890)
        self.assertEqual(self.login()[1][b"retry-after"], b"10")

    def test_restart(self):
        self.block()
        self.load_app()
        self.module.utc_now = lambda: self.now
        self.assertEqual(self.login()[0], 429)

    def test_ip(self):
        for i in range(5):
            self.assertEqual(self.login(str(i), headers={
                "x-forwarded-for": f"198.51.100.{i}"})[0], 401)
        self.assertEqual(self.login()[0], 429)
        self.assertEqual(self.login(ip="192.0.2.2", password="senha-de-teste")[0], 200)

    def test_trusted_proxy(self):
        with patch.object(self.module, "TRUSTED", (self.module.ip_network("192.0.2.1/32"),)):
            for i in range(5):
                forwarded = f"203.0.113.{i}, 198.51.100.1"
                self.assertEqual(self.login(str(i), headers={"x-forwarded-for": forwarded})[0], 401)
            self.assertEqual(self.login(headers={"x-forwarded-for": "198.51.100.1"})[0], 429)
            self.assertEqual(self.login(headers={"x-forwarded-for": "198.51.100.2"})[0], 401)

    def test_user(self):
        for i, user in enumerate(["Admin", " admin ", "ADMIN", "AdMin", "Ａdmin"]):
            self.assertEqual(self.login(user, ip=f"192.0.2.{i}")[0], 401)
        self.assertEqual(self.login(ip="192.0.2.9")[0], 429)
        self.assertEqual(self.login("outro", ip="192.0.2.9")[0], 401)

    def test_concurrent(self):
        with ThreadPoolExecutor(max_workers=10) as pool:
            codes = list(pool.map(lambda _: self.login()[0], range(10)))
        self.assertEqual(sorted(codes), [401] * 5 + [429] * 5)

    def test_session_csrf_logout(self):
        _, headers, body = self.login(password="senha-de-teste")
        cookie = SimpleCookie(headers[b"set-cookie"].decode())[self.module.COOKIE_NAME]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "strict")
        auth = {"cookie": cookie.key + "=" + cookie.value}
        self.assertEqual(self.call("session", headers=auth)[2]["csrf_token"], body["csrf_token"])
        self.assertEqual(self.call("logout", headers=auth)[0], 403)
        auth["x-csrf-token"] = body["csrf_token"]
        self.assertEqual(self.call("logout", headers=auth)[0], 200)
        self.assertEqual(self.call("session", headers=auth)[0], 401)


if __name__ == "__main__":
    unittest.main()
