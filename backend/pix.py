"""Pix estático BR Code, gerado localmente sem consulta ao DICT."""
import base64
import binascii
import os
import re
import secrets
import string
import unicodedata
from io import BytesIO

import qrcode


def crc16(text):
    return f"{binascii.crc_hqx(text.encode('ascii'), 0xFFFF):04X}"


def field(tag, value):
    size = len(value.encode("ascii"))
    if not 1 <= size <= 99:
        raise ValueError("Tamanho de campo inválido")
    return f"{tag}{size:02d}{value}"


def receiver_text(variable, limit):
    text = unicodedata.normalize("NFD", os.getenv(variable, "").strip().upper())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = " ".join(text.split())
    if not 1 <= len(text) <= limit or not re.fullmatch(r"[A-Z][A-Z0-9 .'-]*", text):
        raise ValueError("Nome ou cidade inválidos")
    return text


def valid_document(value):
    if len(set(value)) == 1:
        return False
    for n in (len(value) - 2, len(value) - 1):
        total = sum(int(c) * (2 + (n - i - 1) % (10 if len(value) == 11 else 8))
                    for i, c in enumerate(value[:n]))
        if (total * 10 % 11) % 10 != int(value[n]):
            return False
    return True


def receiver_key():
    key = os.getenv("PIX_KEY", "").strip()
    if not key.isascii() or not 1 <= len(key) <= 77:
        raise ValueError("Chave inválida")
    if re.fullmatch(r"[0-9]{11}(?:[0-9]{3})?", key) and valid_document(key):
        return key
    if re.fullmatch(r"\+[1-9][0-9]{7,14}", key):
        return key
    if re.fullmatch(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", key):
        return key
    if re.fullmatch(r"[a-z0-9_+%-]+(?:\.[a-z0-9_+%-]+)*@[a-z0-9]+(?:-[a-z0-9]+)*(?:\.[a-z0-9]+(?:-[a-z0-9]+)*)*\.[a-z]{2,}", key):
        return key
    raise ValueError("Chave inválida")


def payload(cents, txid):
    if type(cents) is not int or not 0 < cents <= 999_999_999_999:
        raise ValueError("Valor inválido")
    if not re.fullmatch("[a-zA-Z0-9]{1,25}", txid):
        raise ValueError("TXID inválido")
    merchant = field("00", "br.gov.bcb.pix") + field("01", receiver_key())
    text = "".join((
        field("00", "01"), field("26", merchant), field("52", "0000"),
        field("53", "986"), field("54", f"{cents // 100}.{cents % 100:02d}"),
        field("58", "BR"), field("59", receiver_text("PIX_RECEIVER_NAME", 25)),
        field("60", receiver_text("PIX_RECEIVER_CITY", 15)),
        field("62", field("05", txid)), "6304"
    ))
    return text + crc16(text)


def generate(cents):
    """Retorna o TXID, o PNG e o mesmo BR Code codificado na imagem."""
    txid = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(25))
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,
                       box_size=8, border=4)
    code = payload(cents, txid)
    qr.add_data(code, optimize=0)
    qr.make(fit=True)
    output = BytesIO()
    qr.make_image().save(output, format="PNG")
    return txid, output.getvalue(), code


def data_url(png):
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")
