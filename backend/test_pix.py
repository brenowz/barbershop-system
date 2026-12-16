"""Pix fictício. Leitura independente de PNG versão 8-M sem usar o gerador."""
import base64
import io
from http.cookies import SimpleCookie
import os
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

import test_login
from PIL import Image


def decode_v8_m(png):
    # PNG limpo, sem rotação. Amostra o centro de cada módulo após a margem.
    image = Image.open(io.BytesIO(png)).convert("L")
    assert image.size == (456, 456)
    def dark(x, y):
        return int(image.getpixel((36 + 8*x, 36 + 8*y)) < 128)

    # Bits 10..12 da informação de formato (máscara fixa 0x5412).
    fmt = sum(dark(14-i, 8) << i for i in range(9, 15)) ^ 0x5412
    mask = (fmt >> 10) & 7
    assert (fmt >> 13) == 0
    centers = [(a, b) for a in (6, 24, 42) for b in (6, 24, 42)
               if (a, b) not in [(6, 6), (6, 42), (42, 6)]]
    bits = []
    for pair, right in enumerate(range(48, 0, -2)):
        if right <= 6:
            right -= 1
        for y in (range(49) if pair % 2 else reversed(range(49))):
            for x in (right, right-1):
                if x == 6 or y == 6 or (x <= 8 and y <= 8):
                    continue
                if (x >= 41 and y <= 8) or (y >= 41 and x <= 8):
                    continue
                if (x >= 38 and y <= 5) or (y >= 38 and x <= 5):
                    continue
                if any(abs(a-x) <= 2 and abs(b-y) <= 2 for a, b in centers):
                    continue
                v = x*y
                masks = ((x+y)%2, y%2, x%3, (x+y)%3, (y//2+x//3)%2,
                         v%2+v%3, (v%2+v%3)%2, ((x+y)%2+v%3)%2)
                bits.append(str(dark(x, y) ^ (masks[mask] == 0)))
    # Quatro blocos de 38, 38, 39 e 39 bytes, seguidos de paridade.
    words = ["".join(bits[i:i+8]) for i in range(0, 154*8, 8)]
    raw = "".join("".join(words[i:152:4]) + (words[150+i] if i >= 2 else "")
                  for i in range(4))
    assert raw[:4] == "0100"
    count = int(raw[4:12], 2)
    return bytes(int(raw[i:i+8], 2) for i in range(12, 12+count*8, 8)).decode("ascii")


def parse(text):
    fields = {}
    while text:
        tag, size = text[:2], int(text[2:4])
        assert tag not in fields and len(text) >= 4 + size
        fields[tag], text = text[4:4+size], text[4+size:]
    return fields


def run():
    fixture = test_login.LoginTests
    fixture.setUpClass()
    try:
        app = fixture.module
        pix = app.pix
        assert pix.crc16("123456789") == "29B1"
        # Banco Central, Manual de Padrões para Iniciação do Pix, exemplo estático.
        sample = ("00020126580014br.gov.bcb.pix0136123e4567-e12b-12d1-a456-426655440000"
                  "5204000053039865802BR5913Fulano de Tal6008BRASILIA62070503***6304")
        assert pix.crc16(sample) == "1D3D"
        body = dict(customer_name="Teste", service_ids=["barba"], expected_prices_cents={"barba": 1200})
        key = str(uuid4())

        def send(data=body, operation=key):
            return fixture().call("/api/orders", data, headers={"idempotency-key": operation})

        def counts():
            with app.database() as db:
                return tuple(db.execute("SELECT COUNT(*) FROM " + name).fetchone()["count"]
                             for name in ("orders", "order_items", "public_pix"))

        for name, invalid in (("PIX_KEY", "invalida"), ("PIX_RECEIVER_NAME", "A"*26),
                              ("PIX_RECEIVER_CITY", "A"*16)):
            with patch.dict(os.environ, {name: invalid}):
                assert send()[0] == 503
            with patch.dict(os.environ):
                del os.environ[name]
                assert send()[0] == 503
        with patch.object(pix, "generate", side_effect=RuntimeError):
            assert send()[0] == 503
        assert counts() == (0, 0, 0)
        assert send(dict(body, receiver="outro"))[0] == 422
        with ThreadPoolExecutor(max_workers=8) as pool:
            replies = list(pool.map(lambda _: send(), range(8)))
        assert sorted(r[0] for r in replies) == [200]*7 + [201]
        order = replies[0][2]
        assert all(r[2] == order for r in replies)
        assert order["status"] == "PENDING" and counts() == (1, 1, 1)
        assert send(dict(body, customer_name="Outro"))[0] == 409
        assert send(dict(body, expected_prices_cents={"barba": 1250}))[0] == 409
        fixture.load_app()
        with patch.dict(os.environ, PIX_KEY="outro@example.com"):
            assert send()[2] == order
        assert counts() == (1, 1, 1)
        with app.database() as db:
            db.execute("INSERT INTO admins(username,password_hash) VALUES (%s,%s)",
                       ("Admin", fixture.password_hash))
        client = fixture()
        _, headers, login = client.login(password="senha-de-teste")
        cookie = SimpleCookie(headers[b"set-cookie"].decode())[app.COOKIE_NAME]
        auth = {"cookie": cookie.key + "=" + cookie.value, "x-csrf-token": login["csrf_token"]}
        assert client.call(f"orders/{order['id']}/pix", method="GET")[0] == 401
        assert client.call(f"orders/{order['id']}/pix", headers=auth, method="GET")[2]["pix_qr_data_url"] == order["pix_qr_data_url"]
        assert client.call(f"orders/{order['id']}/amount", {"amount": 100}, headers=auth, method="PATCH")[0] == 409
        assert client.call(f"orders/{order['id']}/confirm", {"receipt_verified": True, "bank_reference": "TESTE", "expected_total_cents": 1200}, headers=auth)[0] == 200
        assert send()[2]["status"] == "PAID" and send()[2]["pix_qr_data_url"] is None
        assert send()[2]["pix_copy_paste"] is None
        text = decode_v8_m(base64.b64decode(order["pix_qr_data_url"].split(",")[1]))
        with app.database() as db:
            txid = db.execute("SELECT txid FROM public_pix WHERE order_id=%s", (order["id"],)).fetchone()["txid"]
        assert len(txid) == 25 and txid.isascii() and txid.isalnum()
        assert text == order["pix_copy_paste"] == pix.payload(1200, txid)
        text = pix.payload(1200, "MC1")
        fields = parse(text)
        assert fields == {"00":"01", "26":"0014br.gov.bcb.pix0117teste@example.com",
                          "52":"0000", "53":"986", "54":"12.00", "58":"BR",
                          "59":"JOAO EXEMPLO", "60":"SALVADOR", "62":"0503MC1", "63":"BDF1"}
        assert parse(pix.payload(1, "A"*25))["54"] == "0.01"
        legacy_key = str(uuid4())
        original = send(operation=legacy_key)[2]
        with app.database() as db:
            db.execute("UPDATE public_pix SET payload=NULL WHERE order_id=%s", (original["id"],))
        fixture.load_app()
        with patch.dict(os.environ, PIX_KEY="outra@example.com"):
            status, _, old = send(operation=legacy_key)
        assert status == 200 and old == {**original, "pix_copy_paste": None}
        print("OK: texto idêntico ao PNG, recuperação de QR legado")
        print("OK: CRC, BR Code, leitura PNG, TXID, falhas, rollback, concorrência, conflito e reinício")
    finally:
        fixture.doClassCleanups()


if __name__ == "__main__":
    with patch.dict(os.environ, PIX_KEY="teste@example.com", PIX_RECEIVER_NAME="João Exemplo",
                    PIX_RECEIVER_CITY="Salvador"):
        run()
