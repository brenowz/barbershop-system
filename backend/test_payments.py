"""Transições e histórico em cópia isolada com Pix fictício."""
import os
from concurrent.futures import ThreadPoolExecutor
from http.cookies import SimpleCookie
from unittest.mock import patch
from uuid import uuid4

import test_login


@patch.dict(os.environ, PIX_KEY="teste@example.com", PIX_RECEIVER_NAME="Teste",
            PIX_RECEIVER_CITY="Salvador")
def run():
    fixture = test_login.LoginTests
    fixture.setUpClass()
    try:
        client = fixture()
        client.setUp()
        app = fixture.module
        _, headers, login = client.login(password="senha-de-teste")
        cookie = SimpleCookie(headers[b"set-cookie"].decode())[app.COOKIE_NAME]
        session = {"cookie": cookie.key + "=" + cookie.value}
        auth = {**session, "x-csrf-token": login["csrf_token"]}

        def get(path):
            status, _, data = client.call(path, headers=auth, method="GET")
            assert status == 200, data
            return data

        def act(i, action, ref="TESTE", creds=auth, expected=1200):
            body = {"receipt_verified": True, "bank_reference": ref, "expected_total_cents": expected} if action == "confirm" else None
            if action == "amount":
                body = {"amount": 150}
            return client.call(f"orders/{i}/{action}", body, headers=creds,
                               method="PATCH" if action == "amount" else "POST")[0]

        def create(key):
            return client.call("/api/orders", {"customer_name": "Teste", "service_ids": ["barba"],
                               "expected_prices_cents": {"barba": 1200}}, headers={"idempotency-key": key})

        keys = [str(uuid4()) for _ in range(6)]
        for key in keys:
            assert create(key)[0] == 201
        for action in ("reject", "confirm"):
            assert act(1, action, creds={}) == 401
            assert act(1, action, creds=session) == 403
        assert client.call("payments", method="GET")[0] == 401
        assert act(1, "confirm", "<bad>") == 422
        assert act(1, "confirm", " Ab- 123 ") == 200
        assert act(2, "confirm", "ab-123") == 409
        assert act(2, "reject") == 200
        for i in (1, 2):
            for action in ("confirm", "reject", "amount"):
                assert act(i, action) == 409
        assert client.call("orders/2/pix", headers=auth, method="GET")[0] == 404
        code, _, replay = create(keys[1])
        assert code == 200 and replay["id"] == 2 and replay["status"] == "REJECTED"
        assert replay["pix_copy_paste"] is None
        assert not replay["pix_qr_data_url"] and "rejected_by" not in replay
        listing = get("orders")
        assert [o["id"] for o in listing["orders"]] == [6, 5, 4, 3]
        assert listing["summary"] == dict(total=5, pending=4, paid=1, received_cents=1200)
        payment, = get("payments")["payments"]
        assert payment["confirmed_by"] == "Admin" and payment["paid_at"]
        assert payment["bank_reference"] == "AB-123" and payment["items"][0]["name"] == "Barba"
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(lambda a: act(3, a), ["confirm", "reject"])) == [200, 409]
            assert sorted(pool.map(lambda i: act(i, "confirm", "same"), [4, 5])) == [200, 409]
            assert sorted(pool.map(lambda r: act(6, "confirm", r), ["one", "two"])) == [200, 409]
        print("OK: autenticação, CSRF, transições, concorrência, indicadores e Pix recusado")

        with app.database() as db:
            row = db.execute("SELECT * FROM orders WHERE id=2").fetchone()
            assert row["rejected_by"] == "Admin" and row["rejected_at"] and not row["paid_at"]
            db.cursor().executemany("""
                INSERT INTO orders(customer_name,total_cents,status,created_at,paid_at,bank_reference,confirmed_by)
                VALUES ('Legado', 1234, 'PAID', %s, %s, %s, 'Operador anterior')
            """, [("2019-12-31T00:00:00+00:00", "2020-01-01T00:00:00+00:00", ref)
                  for ref in ["OTHER", "OLD"] + [None]*205])
            db.execute("INSERT INTO orders(customer_name,total_cents,status,created_at) VALUES ('Antigo', 100, 'NEEDS_REVIEW', %s)", (app.now_text(),))
        test_login.remigrate()
        legacy = get("orders")["orders"][0]["id"]
        assert act(legacy, "confirm", "NEW") == 409
        assert act(legacy, "amount") == 200
        assert act(legacy, "confirm", "oLd", expected=15000) == 409
        assert act(legacy, "reject") == 200 and act(legacy, "amount") == 409
        before = get("orders")["summary"]
        for ref in ({}, {"bank_reference": None}, {"bank_reference": ""}, {"bank_reference": "  "}):
            status, _, order = create(str(uuid4()))
            assert status == 201
            path = f"orders/{order['id']}/confirm"
            data = {"expected_total_cents": 1200, **ref}
            assert client.call(path, data, headers=auth)[0] == 422
            for invalid in (False, None, 1, "true"):
                assert client.call(path, dict(data, receipt_verified=invalid), headers=auth)[0] == 422
            data["receipt_verified"] = True
            code, _, paid = client.call(path, data, headers=auth)
            assert code == 200 and paid["bank_reference"] is None
            assert paid["confirmed_by"] == "Admin" and paid["paid_at"]
            assert client.call(path, data, headers=auth)[0] == 409
        assert get("orders")["summary"]["received_cents"] == before["received_cents"] + 4800
        with app.database() as db:
            assert db.execute("SELECT COUNT(*) FROM orders WHERE confirmed_by='Admin' AND bank_reference IS NULL").fetchone()["count"] == 4
        print("OK: conferência obrigatória, quatro pagamentos sem referência e totais")
        first = get("payments")
        assert first["pages"] > 8
        rows = [o for page in range(1, first["pages"] + 1)
                for o in get(f"payments?page={page}")["payments"]]
        assert len(rows) == len({o["id"] for o in rows}) == first["total"]
        assert all(o["status"] == "PAID" for o in rows)
        dates = [(o["paid_at"], o["id"]) for o in rows]
        assert dates == sorted(dates, reverse=True)
        assert [o["bank_reference"] for o in rows[-2:]] == ["OLD", "OTHER"]
        assert get("orders")["summary"]["received_cents"] == sum(o["total_cents"] for o in rows)
        print("OK: legado, referências únicas, histórico paginado", len(rows), "pagamentos")
    finally:
        fixture.doClassCleanups()


if __name__ == "__main__":
    run()
