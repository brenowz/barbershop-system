"""Emissão administrativa em PostgreSQL temporário. Executar com python -B backend/test_manual.py."""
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
        with app.database() as db:
            db.execute("INSERT INTO admins(username,password_hash) VALUES (%s,%s)",
                       ("Outro", fixture.password_hash))

        def login(user):
            code, headers, result = client.login(user, "senha-de-teste")
            assert code == 200
            cookie = SimpleCookie(headers[b"set-cookie"].decode())[app.COOKIE_NAME]
            return {"cookie": cookie.key + "=" + cookie.value, "x-csrf-token": result["csrf_token"]}

        auth = login("Admin")
        other = login("Outro")
        custom = dict(mode="custom", customer_name="Exemplo", amount_cents=1255)
        services = dict(mode="services", customer_name="Exemplo", service_ids=["barba", "pezinho"],
                        expected_prices_cents={"barba": 1200, "pezinho": 700})
        fixed = dict(services, discount={"type":"fixed", "value":150})
        percent = dict(services, discount={"type":"percent", "value":1250})
        public = {k:v for k,v in services.items() if k != "mode"}
        key = str(uuid4())

        def issue(data, token=None, creds=auth):
            return client.call("pix/manual", data,
                               headers={**creds, "idempotency-key":token or str(uuid4())})

        def get(path):
            code, _, data = client.call(path, method="GET", headers=auth)
            assert code == 200
            return data

        def counts():
            with app.database() as db:
                return [db.execute("SELECT COUNT(*) FROM " + t).fetchone()["count"]
                        for t in ("orders", "order_items", "public_pix")]

        for route in ("pix/manual", "pix/preview"):
            for creds, code in (({}, 401), ({"cookie": auth["cookie"]}, 403)):
                assert client.call(route, services, headers={**creds, "idempotency-key":key})[0] == code
        for amount in (-1, 0, None, 1000001, 0.25, True, "100"):
            assert issue(dict(custom, amount_cents=amount))[0] == 422
        for discount in ({"type":"percent","value":10000}, {"type":"percent","value":11000},
                         {"type":"fixed","value":1900}, {"type":"fixed","value":1901},
                         {"type":"fixed","value":-10}, {"type":"percent","value":0},
                         {"type":"percent","value":1}, {"type":"fixed","value":1,"percent":20}):
            assert issue(dict(services, discount=discount))[0] == 422
        for invalid in (dict(custom, discount=fixed["discount"]), dict(custom, receiver="outro"),
                        dict(custom, pix_key="outro"), dict(custom, customer_name="   "),
                        dict(services, amount_cents=1), dict(services, total_cents=1),
                        dict(services, service_ids=["barba","barba"]), dict(services, service_ids=["x"])):
            assert issue(invalid)[0] == 422
        assert client.call("/api/orders", dict(public, discount=fixed["discount"]),
                           headers={"idempotency-key":key})[0] == 422
        stale = dict(services, expected_prices_cents={"barba":1,"pezinho":700})
        assert issue(stale)[0] == 409
        assert client.call("pix/preview", stale, headers=auth)[0] == 409
        with patch.object(app.pix, "generate", side_effect=RuntimeError):
            assert issue(percent, key)[0] == 503
            assert issue(custom)[0] == 503
        assert counts() == [0, 0, 0]

        with ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(pool.map(lambda _: issue(percent, key), range(8)))
        assert sorted(r[0] for r in responses) == [200]*7 + [201]
        order = responses[0][2]
        assert all(r[2] == order for r in responses)
        assert counts() == [1, 2, 1]
        assert "pix_copy_paste" not in order
        assert order["total_cents"] == 1662 and order["discount_cents"] == 238
        assert order["status"] == "PENDING" and order["issued_by"] == "Admin"
        assert order["origin"] == "admin" and order["original_cents"] == 1900
        assert issue(fixed, key)[0] == 409
        assert issue(percent, key, other)[0] == 201
        status, _, public_result = client.call("/api/orders", public, headers={"idempotency-key":key})
        assert status == 201 and public_result["total_cents"] == 1900 and "issued_by" not in public_result
        assert issue(services)[2]["total_cents"] == 1900
        assert issue(fixed)[2]["total_cents"] == 1750
        single = issue(custom)[2]
        assert single["total_cents"] == 1255 and single["mode"] == "custom"
        assert issue(dict(custom, amount_cents=1))[0] == 201
        assert issue(dict(custom, amount_cents=1000000))[0] == 201
        assert issue(dict(services, discount={"type":"fixed","value":1899}))[2]["total_cents"] == 1
        fixture.load_app()
        # Preserve o relógio de 2030 da emissão após simular o reinício.
        fixture.module.utc_now = lambda: client.now
        with patch.dict(os.environ, PIX_KEY="outra@example.com"):
            assert issue(percent, key)[2] == order
            assert get(f"orders/{order['id']}/pix")["pix_qr_data_url"] == order["pix_qr_data_url"]
        assert client.call(f"orders/{order['id']}/amount", {"amount":40}, headers=auth, method="PATCH")[0] == 409
        assert client.call(f"orders/{order['id']}/confirm", {"receipt_verified": True, "bank_reference":"ABC123", "expected_total_cents": 1662}, headers=other)[0] == 200
        assert client.call(f"orders/{single['id']}/reject", headers=auth)[0] == 200
        assert issue(percent, key)[2]["pix_qr_data_url"] is None
        assert get("orders")["summary"]["received_cents"] == 1662
        payment, = get("payments")["payments"]
        assert payment["confirmed_by"] == "Outro" and payment["issued_by"] == "Admin"
        assert payment["discount_type"] == "percent" and payment["discount_value"] == 1250
        assert payment["total_cents"] == 1662 and len(payment["items"]) == 2
        print("OK: modalidades, limites, segurança, arredondamento, rollback, concorrência, histórico e valor líquido")
    finally:
        fixture.doClassCleanups()


if __name__ == "__main__":
    run()
