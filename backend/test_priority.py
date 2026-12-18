"""Regressões da fase 2. Usa somente a cópia isolada de test_login."""
import asyncio
import json
import time
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from http.cookies import SimpleCookie
from unittest.mock import patch
from uuid import uuid4

import test_login


async def oversized(app, headers, chunks):
    events = []
    iterator = iter(chunks)

    async def receive():
        # Falha se a aplicação tentar consumir dados depois de ultrapassar o limite.
        return {"type": "http.request", "body": next(iterator), "more_body": True}

    async def send(event):
        events.append(event)

    await app({"type": "http", "method": "POST", "path": "/api/orders",
               "headers": headers}, receive, send)
    assert events[0]["status"] == 413


@patch.dict(os.environ, APP_ENV="development", COOKIE_SECURE="false",
            PIX_KEY="teste@example.com", PIX_RECEIVER_NAME="Teste",
            PIX_RECEIVER_CITY="Salvador", PUBLIC_ORDER_LIMIT="10",
            PUBLIC_ORDER_WINDOW_SECONDS="600")
def run():
    fixture = test_login.LoginTests
    fixture.setUpClass()
    try:
        client = fixture()
        client.setUp()
        dev = fixture.module
        assert dev.app.openapi_url and not dev.COOKIE_SECURE
        assert client.call("/openapi.json", method="GET")[0] == 200
        asyncio.run(oversized(dev.app, [(b"content-length", b"999999")], []))
        asyncio.run(oversized(dev.app, [], [b"x" * dev.MAX_BODY, b"x"]))
        asyncio.run(oversized(dev.app, [(b"content-length", b"1")], [b"x" * (dev.MAX_BODY + 1)]))
        with patch.dict(os.environ, APP_ENV="production"):
            try:
                fixture.load_app()
            except RuntimeError as exc:
                assert "COOKIE_SECURE" in str(exc)
            else:
                raise AssertionError("produção insegura")
            with patch.dict(os.environ, COOKIE_SECURE="true"):
                fixture.load_app()
                for path in ("/docs", "/redoc", "/openapi.json"):
                    assert client.call(path, method="GET")[0] == 404
                status, headers, _ = client.login(password="senha-de-teste")
                assert status == 200 and b"Secure" in headers[b"set-cookie"]
                assert headers[b"cache-control"] == b"no-store"
                assert headers[b"x-frame-options"] == b"DENY"
                assert headers[b"x-content-type-options"] == b"nosniff"
                assert client.call("session")[1][b"cache-control"] == b"no-store"
        print("OK: tamanho declarado e segmentado, desenvolvimento, produção e cabeçalhos")

        fixture.load_app()
        client.setUp()
        body = dict(customer_name="Teste", service_ids=["barba"], expected_prices_cents={"barba": 1200})

        def issue(key, ip="192.0.2.1", forwarded="192.0.2.5"):
            return client.call("/api/orders", body, headers={"idempotency-key": key,
                               "x-forwarded-for": forwarded}, ip=ip)

        with patch.dict(os.environ, PIX_KEY=""):
            assert issue(str(uuid4()))[0] == 503
        key = str(uuid4())
        first = issue(key)
        assert first[0] == 201
        with ThreadPoolExecutor(6) as pool:
            codes = list(pool.map(lambda _: issue(str(uuid4()))[0], range(13)))
        assert codes.count(201) == 9 and codes.count(429) == 4
        fixture.load_app()
        module = fixture.module
        module.utc_now = lambda: client.now
        status, headers, _ = issue(str(uuid4()), forwarded="203.0.113.8")
        assert status == 429 and headers[b"retry-after"] == b"600"
        blocked = str(uuid4())
        with patch.dict(os.environ, PROXY_TRACE_ENABLED="0", PROXY_TRACE_SECRET="ab"*32,
                        PROXY_TRACE_KEYS=f"{key},{blocked}",
                        PROXY_TRACE_UNTIL=str(int(time.time()) + 900)), \
                patch.object(module.logging.getLogger("uvicorn.error"), "info") as log:
            assert issue(key)[0] == 200
            os.environ["PROXY_TRACE_ENABLED"] = "1"
            assert issue(str(uuid4()))[0] == 429
            log.assert_not_called()

            def sample(k, forwarded, status=200):
                log.reset_mock()
                assert issue(k, forwarded=forwarded)[0] == status
                log.assert_called_once()
                raw = log.call_args.args[1]
                assert all(v not in raw for v in (k, "ab"*32, "192.0.", "203.0.", "bad"))
                return json.loads(raw)

            a = sample(blocked, "203.0.113.9", 429)
            assert a["sample"] == 2 and a["effective"] == a["peer"]["id"]
            with patch.object(module, "TRUSTED", (module.ip_network("192.0.2.1/32"),)):
                b = sample(key, "bad, 203.0.113.9")
                assert b["nearest_first"][1] == "invalid" and b["peer"]["trusted"]
                assert b["effective"] == a["nearest_first"][0]["id"]
                assert sample(key, "192.0.2.8, 203.0.113.9")["effective"] == b["effective"]
                assert sample(key, "203.0.113.10")["effective"] != b["effective"]
                assert sample(key, "bad")["effective"] == "unknown"
            log.reset_mock()
            os.environ["PROXY_TRACE_UNTIL"] = "1"
            assert issue(key)[0] == 200
            log.assert_not_called()
        assert issue(key)[0:3:2] == (200, first[2])
        assert issue(str(uuid4()), ip="192.0.2.2")[0] == 201
        client.now += timedelta(seconds=599)
        assert issue(str(uuid4()))[1][b"retry-after"] == b"1"
        client.now += timedelta(seconds=1)
        assert issue(str(uuid4()))[0] == 201
        with module.database() as db:
            assert db.execute("SELECT COUNT(*) FROM public_issues").fetchone()["count"] == 1
            assert db.execute("SELECT COUNT(*) FROM public_pix").fetchone()["count"] == 12
        print("OK: rollback, limite concorrente, IP, reinício, recuperação, janela e limpeza")

        _, headers, login = client.login(password="senha-de-teste")
        cookie = SimpleCookie(headers[b"set-cookie"].decode())[module.COOKIE_NAME]
        auth = {"cookie": cookie.key + "=" + cookie.value, "x-csrf-token": login["csrf_token"]}
        with module.database() as db:
            db.cursor().executemany("INSERT INTO orders(customer_name,total_cents,status,created_at) "
                           "VALUES ('Legado',1200,'PENDING',%s)", [(module.now_text(),)] * 16)

        def listing(page):
            status, headers, data = client.call("orders?page=" + str(page), headers=auth, method="GET")
            assert status == 200 and headers[b"cache-control"] == b"no-store"
            return data

        a, b = listing(1), listing(2)
        assert a["summary"] == b["summary"] == dict(total=28, paid=0, pending=28, received_cents=0)
        assert len(a["orders"]) == 25 and len(b["orders"]) == 3
        assert [o["id"] for o in a["orders"] + b["orders"]] == sorted({o["id"] for o in a["orders"] + b["orders"]}, reverse=True)
        latest = a["orders"][0]["id"]
        assert all(o["items"][0]["id"] == "barba" for o in b["orders"])
        assert listing(3)["page"] == 2
        print("OK: paginação, itens e indicadores globais")

        def confirm(amount):
            payload = {"receipt_verified": True, "bank_reference": "TESTE-28", "expected_total_cents": amount}
            return client.call(f"orders/{latest}/confirm", payload, headers=auth)

        for invalid in (True, 0, -1, "1200", 1200.0, None):
            assert confirm(invalid)[0] == 422
        assert client.call(f"orders/{latest}/confirm", {"receipt_verified": True, "bank_reference": "REF"}, headers=auth)[0] == 422
        # Uma segunda conexão detém o bloqueio de escrita e muda o valor conferido.
        with ThreadPoolExecutor(1) as pool:
            with module.database() as db:
                db.execute("UPDATE orders SET total_cents=1500 WHERE id=%s", (latest,))
                future = pool.submit(confirm, a["orders"][0]["total_cents"])
            status, headers, _ = future.result()
        assert status == 409 and headers[b"x-checkout-conflict"] == b"amount"
        current = listing(1)["orders"][0]
        assert current["status"] == "PENDING" and current["bank_reference"] is None
        assert confirm(current["total_cents"])[0] == 200
        assert listing(2)["summary"] == dict(total=28, pending=27, paid=1, received_cents=1500)
        print("OK: centavos estritos, alteração concorrente e nova conferência")
    finally:
        fixture.doClassCleanups()


if __name__ == "__main__":
    run()
