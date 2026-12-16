"""Sondas ASGI com o papel restrito no cluster descartável do executor."""
from concurrent.futures import ThreadPoolExecutor
import os
import sys
from unittest.mock import patch
from uuid import uuid4

import test_login


def issue(client, key):
    return client.call(
        "/api/orders",
        dict(customer_name="Exemplo", service_ids=["barba"], expected_prices_cents={"barba": 1200}),
        headers={"idempotency-key": key},
    )


def exercise(client):
    def login(name):
        code, headers, data = client.login(name, password=os.environ["TEST_ADMIN_PASSWORD"])
        assert code == 200, code
        return {"cookie": headers[b"set-cookie"].decode().split(";")[0],
                "x-csrf-token": data["csrf_token"]}

    admins = [login("um"), login("dois")]

    def manual(i):
        code, _, data = client.call(
            "pix/manual", dict(mode="custom", customer_name="Teste", amount_cents=1200),
            headers={**admins[i % 2], "idempotency-key": str(uuid4())})
        assert code == 201, ("manual", i, code)
        return data["id"]

    ids = {manual(i) for i in range(150)}
    assert len(ids) == 150
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [pool.submit(manual, i) for i in range(2)]
        public = [pool.submit(issue, client, str(uuid4())) for _ in range(2)]
        simultaneous = [job.result() for job in jobs]
        for job in public:
            code, _, data = job.result()
            assert code == 201, code
            simultaneous.append(data["id"])
        assert len(set(simultaneous) - ids) == 4

    assert client.call(f"orders/{simultaneous[0]}/confirm",
                       dict(receipt_verified=True, expected_total_cents=1200),
                       headers=admins[0])[0] == 200
    assert client.call(f"orders/{simultaneous[1]}/reject", headers=admins[1])[0] == 200
    for auth in admins:
        assert client.call("orders", method="GET", headers=auth)[2]["summary"]["received_cents"] == 2400
        assert client.call("logout", headers=auth)[0] == 200
    print("OK: 150 cobranças + dois administradores e dois clientes simultâneos")


if __name__ == "__main__":
    test_login.isolated_database()
    url = os.environ["DATABASE_URL"]
    assert url.startswith("postgresql://mauro_app:") and "@127.0.0.1:" in url
    assert url.split("@")[1].split("/")[0] == os.environ["MAURO_TEST_URL"].split("@")[1].split("/")[0]
    with patch("dotenv.load_dotenv"):
        import main
    client = test_login.LoginTests()
    client.module = main
    expected = sys.argv[1]
    assert client.call("/api/health", method="GET")[0] == 200
    assert client.call("/api/health/db", method="GET")[0] == (503 if expected == "503" else 200)
    if expected == "stress":
        exercise(client)
    else:
        key = "00000000-0000-4000-8000-000000000001"
        status, _, data = issue(client, str(uuid4()) if expected == "new" else key)
        assert status == (201 if expected == "new" else int(expected)), status
        if status == 503:
            assert data == {"detail": "Banco temporariamente indisponível."}
        elif expected != "new":
            assert data["id"] == 2
