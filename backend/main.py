"""API, persistência SQLite e páginas do Mauro Cortes Barbershop."""

import hashlib
import json
import math
import os
import re
import secrets
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from ipaddress import ip_address
from pathlib import Path
from typing import Literal
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictBool, StrictInt
from starlette.datastructures import MutableHeaders

# Suporta tanto backend.main no Uvicorn quanto main no utilitário de administração.
if __package__:
    from . import pix
else:
    import pix


# ==========================================
# CONFIGURAÇÕES
# ==========================================

BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BACKEND_DIR.parent
DB_PATH = BACKEND_DIR / "barbershop.db"

load_dotenv(BACKEND_DIR / ".env")

COOKIE_SECURE = (
    os.getenv("COOKIE_SECURE", "false").lower() == "true"
)

ENVIRONMENT = os.getenv("APP_ENV", "development").strip().lower()
if ENVIRONMENT not in {"development", "production"}:
    raise RuntimeError("APP_ENV deve ser development ou production")
PRODUCTION = ENVIRONMENT == "production"
if PRODUCTION and not COOKIE_SECURE:
    raise RuntimeError("Produção exige COOKIE_SECURE=true")

PUBLIC_LIMIT = int(os.getenv("PUBLIC_ORDER_LIMIT", "10"))
PUBLIC_WINDOW = int(os.getenv("PUBLIC_ORDER_WINDOW_SECONDS", "600"))
if min(PUBLIC_LIMIT, PUBLIC_WINDOW) < 1:
    raise RuntimeError("Limite e janela devem ser positivos")
MAX_BODY = 32 * 1024
PAGE_SIZE = 25

COOKIE_NAME = "mauro_admin_session"
SESSION_HOURS = 8

HASHER = PasswordHasher()
LOGIN_LIMIT = 5
LOGIN_WINDOW = 15 * 60
LOGIN_BLOCK = 15 * 60
DUMMY_HASH = HASHER.hash(secrets.token_urlsafe(32))

app = FastAPI(
    title="Mauro Cortes Barbershop API",
    version="0.4.0",
    openapi_url=None if PRODUCTION else "/openapi.json",
)


class HttpPolicy:
    """Limita o corpo antes do parser JSON, inclusive em transferências segmentadas."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"]

        async def respond(event):
            if event["type"] == "http.response.start":
                headers = MutableHeaders(scope=event)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["Referrer-Policy"] = "same-origin"
                if path.startswith("/api/admin/") or path == "/admin.html":
                    headers["Cache-Control"] = "no-store"
            await send(event)

        if scope["method"] not in {"POST", "PATCH", "PUT", "DELETE"}:
            return await self.app(scope, receive, respond)

        async def reject():
            response = JSONResponse({"detail": "Requisição muito grande."}, status_code=413)
            await response(scope, receive, respond)

        for key, value in scope["headers"]:
            if key.lower() == b"content-length":
                if not value.isdigit() or len(value) > 12 or int(value) > MAX_BODY:
                    return await reject()
        body = bytearray()
        while True:
            event = await receive()
            if event["type"] == "http.disconnect":
                return
            chunk = event.get("body", b"")
            if len(body) + len(chunk) > MAX_BODY:
                return await reject()
            body.extend(chunk)
            if not event.get("more_body"):
                break

        delivered = False

        async def replay():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body)}

        await self.app(scope, replay, respond)


app.add_middleware(HttpPolicy)


# ==========================================
# CATÁLOGO OFICIAL
# ==========================================

CATALOG = {
    "corte-maquina": {
        "name": "Corte Máquina",
        "price_cents": 2500,
        "variable": False
    },
    "corte-tesoura": {
        "name": "Corte Tesoura",
        "price_cents": 3500,
        "variable": False
    },
    "corte-tesoura-maquina": {
        "name": "Corte Tesoura + Máquina",
        "price_cents": 3000,
        "variable": False
    },
    "barba": {
        "name": "Barba",
        "price_cents": 1200,
        "variable": False
    },
    "cavanhaque": {
        "name": "Cavanhaque",
        "price_cents": 800,
        "variable": False
    },
    "sobrancelha": {
        "name": "Sobrancelha",
        "price_cents": 800,
        "variable": False
    },
    "pezinho": {
        "name": "Pezinho",
        "price_cents": 700,
        "variable": False
    },
    "pigmentacao": {
        "name": "Pigmentação",
        "price_cents": 1500,
        "variable": False
    },
    "luzes": {
        "name": "Luzes",
        "price_cents": 8000,
        "variable": False
    },
    "nevou": {
        "name": "Nevou",
        "price_cents": 9000,
        "variable": False
    },
    "corte-sobrancelha": {
        "name": "Corte Tesoura + Sobrancelha",
        "price_cents": 3500,
        "variable": False
    },
    "corte-pigmentacao": {
        "name": "Corte + Pigmentação",
        "price_cents": 3700,
        "variable": False
    }
}


# ==========================================
# MODELOS
# ==========================================

class OrderCreate(BaseModel):
    model_config = {"extra": "forbid"}

    # Apenas para conferir o que foi exibido. Nunca define o preço cobrado.
    expected_prices_cents: dict[str, StrictInt] = Field(min_length=1, max_length=30)
    customer_name: str = Field(
        min_length=2,
        max_length=100
    )
    service_ids: list[str] = Field(
        min_length=1,
        max_length=30
    )


class Discount(BaseModel):
    model_config = {"extra": "forbid"}
    type: Literal["fixed", "percent"]
    # Centavos ou centésimos de percentual (1250 = 12,50%).
    value: StrictInt = Field(gt=0, le=1_000_000)


class ServicePix(OrderCreate):
    mode: Literal["services"]
    discount: Discount | None = None


class CustomPix(BaseModel):
    model_config = {"extra": "forbid"}
    mode: Literal["custom"]
    customer_name: str = Field(min_length=2, max_length=100)
    amount_cents: StrictInt = Field(ge=1, le=1_000_000)


ManualPix = ServicePix | CustomPix


class LoginData(BaseModel):
    username: str
    password: str


class AmountUpdate(BaseModel):
    amount: Decimal = Field(gt=0)


class PaymentConfirmation(BaseModel):
    expected_total_cents: StrictInt = Field(gt=0)
    receipt_verified: StrictBool
    bank_reference: str | None = Field(default=None, max_length=150)


# ==========================================
# SQLITE
# ==========================================

@contextmanager
def database():
    connection = sqlite3.connect(
        DB_PATH,
        timeout=10
    )

    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")

    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def utc_now():
    return datetime.now(timezone.utc)


def now_text():
    return utc_now().isoformat()


def ensure_order_tables(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_name TEXT NOT NULL,
            total_cents INTEGER NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)

    db.execute("""
        CREATE TABLE IF NOT EXISTS order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            service_id TEXT NOT NULL,
            service_name TEXT NOT NULL,
            price_cents INTEGER NOT NULL,
            FOREIGN KEY (order_id)
                REFERENCES orders(id)
        )
    """)

    # Acrescenta colunas sem recriar orders.
    columns = {row["name"] for row in db.execute("PRAGMA table_info(orders)")}
    new_columns = {
        "paid_at": "TEXT",
        "bank_reference": "TEXT",
        "confirmed_by": "TEXT",
        "rejected_by": "TEXT",
        "rejected_at": "TEXT",
        "origin": "TEXT",
        "mode": "TEXT",
        "original_cents": "INTEGER",
        "discount_type": "TEXT",
        "discount_value": "INTEGER",
        "discount_cents": "INTEGER",
        "issued_by": "TEXT"
    }

    for name, column_type in new_columns.items():
        if name not in columns:
            db.execute(f"ALTER TABLE orders ADD COLUMN {name} {column_type}")


def ensure_pix_tables(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS public_pix (
            order_id INTEGER PRIMARY KEY REFERENCES orders(id),
            key_hash TEXT UNIQUE NOT NULL,
            request_hash TEXT NOT NULL,
            txid TEXT UNIQUE NOT NULL,
            png BLOB NOT NULL,
            payload TEXT
        )
    """)

    # Não reconstruir cobranças antigas com a chave atual do recebedor.
    if "payload" not in {row["name"] for row in db.execute("PRAGMA table_info(public_pix)")}:
        db.execute("ALTER TABLE public_pix ADD COLUMN payload TEXT")

    db.execute("""
        CREATE INDEX IF NOT EXISTS payment_history
        ON orders(status, paid_at DESC, id DESC)
    """)

    db.execute("CREATE INDEX IF NOT EXISTS items_by_order ON order_items(order_id)")
    db.execute("""
        CREATE TABLE IF NOT EXISTS public_issues (
            bucket TEXT NOT NULL, issued_at REAL NOT NULL
        )
    """)
    db.execute("CREATE INDEX IF NOT EXISTS issues_by_ip ON public_issues(bucket, issued_at)")
    db.execute("CREATE INDEX IF NOT EXISTS issues_by_time ON public_issues(issued_at)")


def ensure_admin_tables(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS admins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL
        )
    """)

    db.execute("""
        CREATE TABLE IF NOT EXISTS login_failures (
            bucket TEXT NOT NULL,
            failed_at REAL NOT NULL,
            expires_at REAL NOT NULL
        )
    """)
    db.execute("""
        CREATE INDEX IF NOT EXISTS login_failures_bucket
        ON login_failures(bucket, failed_at)
    """)
    db.execute("""
        CREATE INDEX IF NOT EXISTS login_failures_expiry
        ON login_failures(expires_at)
    """)

    # Sessões de login
    db.execute("""
        CREATE TABLE IF NOT EXISTS login_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            admin_id INTEGER NOT NULL,
            token_hash TEXT UNIQUE NOT NULL,
            csrf_token TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            FOREIGN KEY (admin_id)
                REFERENCES admins(id)
        )
    """)


def initialize_database():
    """Aplica as alterações aditivas na mesma conexão, inclusive em bancos legados."""
    with database() as db:
        ensure_order_tables(db)
        ensure_pix_tables(db)
        ensure_admin_tables(db)


initialize_database()


# ==========================================
# SEGURANÇA DAS SESSÕES
# ==========================================

def hash_token(token):
    return hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()


def require_admin(request: Request):
    token = request.cookies.get(COOKIE_NAME)

    if not token:
        raise HTTPException(
            status_code=401,
            detail="Faça login para continuar."
        )

    with database() as db:
        row = db.execute("""
            SELECT
                s.id AS session_id,
                s.csrf_token,
                s.expires_at,
                a.id AS admin_id,
                a.username
            FROM login_sessions s
            JOIN admins a ON a.id = s.admin_id
            WHERE s.token_hash = ?
        """, (hash_token(token),)).fetchone()

    if not row:
        raise HTTPException(
            status_code=401,
            detail="Sessão inválida."
        )

    if datetime.fromisoformat(
        row["expires_at"]
    ) <= utc_now():
        raise HTTPException(
            status_code=401,
            detail="Sessão expirada. Entre novamente."
        )

    # Operações que modificam dados precisam de CSRF.
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        received_csrf = request.headers.get(
            "X-CSRF-Token",
            ""
        )

        if not secrets.compare_digest(
            received_csrf,
            row["csrf_token"]
        ):
            raise HTTPException(
                status_code=403,
                detail="Token de segurança inválido."
            )

    return dict(row)


def get_order_or_404(db, order_id):
    order = db.execute(
        "SELECT * FROM orders WHERE id = ?",
        (order_id,)
    ).fetchone()

    if not order:
        raise HTTPException(
            status_code=404,
            detail="Atendimento não encontrado."
        )

    return order


def items_by_order(db, rows):
    grouped = {row["id"]: [] for row in rows}
    if grouped:
        params = ",".join("?" for _ in grouped)
        for item in db.execute(
            f"SELECT * FROM order_items WHERE order_id IN ({params}) ORDER BY order_id, id",
            tuple(grouped)
        ):
            grouped[item["order_id"]].append(item)
    return grouped


def serialize_order(db, order, items=None):
    if items is None:
        items = items_by_order(db, [order])[order["id"]]
    return {
        "id": order["id"],
        "customer_name": order["customer_name"],
        "total": order["total_cents"] / 100,
        "total_cents": order["total_cents"],
        "status": order["status"],
        "created_at": order["created_at"],
        "paid_at": order["paid_at"],
        "bank_reference": order["bank_reference"],
        "confirmed_by": order["confirmed_by"],
        "origin": order["origin"] or "public",
        "mode": order["mode"] or "services",
        "original_cents": order["original_cents"] or order["total_cents"],
        "discount_type": order["discount_type"],
        "discount_value": order["discount_value"],
        "discount_cents": order["discount_cents"] or 0,
        "issued_by": order["issued_by"],
        "items": [
            {
                "id": item["service_id"],
                "name": item["service_name"],
                "price": item["price_cents"] / 100
            }
            for item in items
        ]
    }


def decimal_to_cents(amount):
    try:
        cents = amount * 100

        if (
            not cents.is_finite()
            or cents != cents.to_integral_value()
            or cents <= 0
            or cents > 100_000_000
        ):
            raise ValueError

        return int(cents)
    except (InvalidOperation, ValueError):
        raise HTTPException(
            status_code=422,
            detail="Informe um valor monetário válido."
        )


# ==========================================
# ROTAS PÚBLICAS
# ==========================================

@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/catalog")
def get_catalog():
    return [
        {
            "id": service_id,
            "name": service["name"],
            "price": service["price_cents"] / 100,
            "price_cents": service["price_cents"],
            "variable": service["variable"]
        }
        for service_id, service in CATALOG.items()
    ]


def calculate_charge(order):
    if isinstance(order, CustomPix):
        original = order.amount_cents
        prices = {}
    else:
        if len(set(order.service_ids)) != len(order.service_ids):
            raise HTTPException(422, "Não envie serviços repetidos.")
        if any(sid not in CATALOG for sid in order.service_ids):
            raise HTTPException(422, "Serviço inválido.")
        prices = {sid: CATALOG[sid]["price_cents"] for sid in order.service_ids}
        if order.expected_prices_cents != prices:
            raise HTTPException(409, "Preços atualizados. Confira o novo total antes de registrar.",
                                headers={"X-Checkout-Conflict": "prices"}
                                if isinstance(order, ServicePix) else None)
        original = sum(prices.values())

    discount = order.discount if isinstance(order, ServicePix) else None
    reduction = 0
    if discount:
        if discount.type == "percent":
            if discount.value >= 10000:
                raise HTTPException(422, "O desconto deve ser menor que 100%.")
            # Arredonda o desconto, nunca o total, com meio centavo para cima.
            reduction = int((Decimal(original) * discount.value / 10000)
                            .quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        else:
            reduction = discount.value
        if not 0 < reduction < original:
            raise HTTPException(422, "O desconto e o valor final devem ser de pelo menos R$ 0,01.")
    return prices, {
        "original_cents": original,
        "discount_cents": reduction,
        "total_cents": original - reduction
    }


@app.post("/api/admin/pix/preview")
def preview_manual_pix(order: ManualPix, admin=Depends(require_admin)):
    return calculate_charge(order)[1]


@app.post("/api/admin/pix/manual", status_code=201)
def manual_pix(order: ManualPix, response: Response, idempotency_key: UUID = Header(),
               admin=Depends(require_admin)):
    return issue_pix(order, response, idempotency_key, admin)


@app.post("/api/orders", status_code=201)
def create_order(order: OrderCreate, request: Request, response: Response,
                 idempotency_key: UUID = Header()):
    return issue_pix(order, response, idempotency_key, bucket=ip_bucket(request))


def reserve_public_issue(db, bucket):
    # A reserva e a limpeza só são confirmadas junto com a emissão.
    now = utc_now().timestamp()
    db.execute("DELETE FROM public_issues WHERE issued_at <= ?", (now - PUBLIC_WINDOW,))
    row = db.execute("""
        SELECT issued_at FROM public_issues WHERE bucket = ?
        ORDER BY issued_at DESC LIMIT 1 OFFSET ?
    """, (bucket, PUBLIC_LIMIT - 1)).fetchone()
    if row:
        retry = max(1, math.ceil(row["issued_at"] + PUBLIC_WINDOW - now))
        raise HTTPException(429, "Limite de emissões atingido. Tente mais tarde.",
                            headers={"Retry-After": str(retry)})
    db.execute("INSERT INTO public_issues VALUES (?, ?)", (bucket, now))


def operation_hashes(order, customer_name, idempotency_key, admin):
    # Mantém as chaves e o formato dos hashes públicos já persistidos.
    if admin:
        key_hash = hash_token(f"admin:{admin['admin_id']}:{idempotency_key}")
        content = order.model_dump()
        content["customer_name"] = customer_name
        if isinstance(order, ServicePix):
            content["service_ids"] = sorted(order.service_ids)
    else:
        key_hash = hash_token(str(idempotency_key))
        content = [customer_name, sorted(order.service_ids), order.expected_prices_cents]
    return key_hash, hash_token(json.dumps(content, sort_keys=True))


def insert_order(db, order, customer_name, prices, totals, admin):
    """Grava o pedido e seus itens dentro da transação de emissão."""
    total_cents = totals["total_cents"]
    discount = order.discount if isinstance(order, ServicePix) else None
    cursor = db.execute("""
        INSERT INTO orders (
            customer_name, total_cents, status, created_at, origin, mode,
            original_cents, discount_type, discount_value, discount_cents, issued_by
        ) VALUES (?, ?, 'PENDING', ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        customer_name, total_cents, now_text(), "admin" if admin else "public",
        order.mode if admin else "services", totals["original_cents"],
        discount.type if discount else None, discount.value if discount else None,
        totals["discount_cents"], admin["username"] if admin else None
    ))
    order_id = cursor.lastrowid

    for service_id, price_cents in prices.items():
        db.execute("""
            INSERT INTO order_items (order_id, service_id, service_name, price_cents)
            VALUES (?, ?, ?, ?)
        """, (order_id, service_id, CATALOG[service_id]["name"], price_cents))
    return order_id


def issue_pix(order, response, idempotency_key, admin=None, *, bucket=None):
    response.headers["Cache-Control"] = "no-store"
    if idempotency_key.version != 4:
        raise HTTPException(422, "Chave de operação inválida.")
    customer_name = order.customer_name.strip()

    if len(customer_name) < 2:
        raise HTTPException(
            status_code=422,
            detail="Informe um nome válido."
        )

    key_hash, request_hash = operation_hashes(order, customer_name, idempotency_key, admin)
    with database() as db:
        # A consulta e a criação compartilham o mesmo bloqueio de escrita.
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("""
            SELECT o.*, p.png, p.payload, p.request_hash FROM public_pix p
            JOIN orders o ON o.id = p.order_id WHERE p.key_hash = ?
        """, (key_hash,)).fetchone()
        if previous:
            if previous["request_hash"] != request_hash:
                raise HTTPException(409, "Operação já utilizada com outros dados.",
                                    headers={"X-Checkout-Conflict": "idempotency"})
            response.status_code = 200
            return issued_order(previous, previous["png"], admin, previous["payload"])

        prices, totals = calculate_charge(order)
        if admin is None:
            reserve_public_issue(db, bucket)
        order_id = insert_order(db, order, customer_name, prices, totals, admin)
        try:
            txid, png, payload = pix.generate(totals["total_cents"], order_id)
        except Exception:
            raise HTTPException(503, "Não foi possível gerar o Pix. Tente novamente ou fale com o barbeiro.") from None
        db.execute("""
            INSERT INTO public_pix (order_id, key_hash, request_hash, txid, png, payload)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (order_id, key_hash, request_hash, txid, png, payload if admin is None else None))
        return issued_order(get_order_or_404(db, order_id), png, admin, payload)


def issued_order(row, png, admin, payload):
    result = {
        "id": row["id"],
        "customer_name": row["customer_name"],
        "total": Decimal(row["total_cents"]).scaleb(-2),
        "total_cents": row["total_cents"],
        "status": row["status"],
        "pix_qr_data_url": pix.data_url(png) if row["status"] == "PENDING" else None,
        "created_at": row["created_at"]
    }
    if admin:
        for name in ("origin", "mode", "issued_by", "original_cents", "discount_type",
                     "discount_value", "discount_cents"):
            result[name] = row[name]
    else:
        result["pix_copy_paste"] = payload if row["status"] == "PENDING" else None
    return result


# ==========================================
# LOGIN ADMINISTRATIVO
# ==========================================

def ip_bucket(request):
    # O servidor ASGI deve aceitar cabeçalhos de proxy só de proxies confiáveis.
    host = request.client.host if request.client else "unknown"
    try:
        address = ip_address(host)
        host = str(getattr(address, "ipv4_mapped", None) or address)
    except ValueError:
        host = "unknown"
    return "ip:" + hash_token(host)


def login_buckets(request, username):
    normalized = unicodedata.normalize("NFKC", username).strip().casefold()
    return (ip_bucket(request), "user:" + hash_token(normalized))


def check_login(data, buckets):
    # Serializa a verificação e a gravação entre processos. Retorna a falha
    # para que o contexto confirme a transação antes de responder com 401.
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        now = utc_now().timestamp()
        db.execute("DELETE FROM login_failures WHERE expires_at <= ?", (now,))
        rows = db.execute("""
            SELECT bucket, COUNT(*) AS failures, MAX(expires_at) AS deadline
            FROM login_failures WHERE bucket IN (?, ?) GROUP BY bucket
        """, buckets).fetchall()
        counts = {row["bucket"]: row["failures"] for row in rows}
        deadline = max((row["deadline"] for row in rows
                        if row["failures"] >= LOGIN_LIMIT), default=None)
        if deadline is not None:
            return None, math.ceil(deadline - now)

        admin = db.execute("""
            SELECT id, username, password_hash
            FROM admins
            WHERE username = ?
        """, (data.username.strip(),)).fetchone()

        try:
            valid = HASHER.verify(
                admin["password_hash"] if admin else DUMMY_HASH, data.password
            )
        except (VerificationError, InvalidHashError):
            valid = False

        if admin and valid:
            return admin, None

        for bucket in buckets:
            expiry = now + LOGIN_WINDOW
            if counts.get(bucket, 0) + 1 >= LOGIN_LIMIT:
                # Mantém as cinco falhas até o fim do bloqueio, sem renová-lo
                # quando chegarem novas requisições durante esse intervalo.
                expiry = now + LOGIN_BLOCK
                db.execute("""
                    UPDATE login_failures SET expires_at = ? WHERE bucket = ?
                """, (expiry, bucket))
            db.execute("""
                INSERT INTO login_failures (bucket, failed_at, expires_at)
                VALUES (?, ?, ?)
            """, (bucket, now, expiry))
        return None, None


@app.post("/api/admin/login")
def admin_login(data: LoginData, request: Request, response: Response):
    admin, retry = check_login(data, login_buckets(request, data.username))
    if retry is not None:
        raise HTTPException(
            status_code=429,
            detail="Muitas tentativas. Tente novamente mais tarde.",
            headers={"Retry-After": str(retry)}
        )
    if not admin:
        raise HTTPException(
            status_code=401,
            detail="Usuário ou senha incorretos."
        )

    token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)

    expires_at = (
        utc_now() + timedelta(hours=SESSION_HOURS)
    ).isoformat()

    with database() as db:
        db.execute("""
            DELETE FROM login_sessions
            WHERE expires_at <= ?
        """, (now_text(),))

        db.execute("""
            INSERT INTO login_sessions (
                admin_id,
                token_hash,
                csrf_token,
                expires_at
            )
            VALUES (?, ?, ?, ?)
        """, (
            admin["id"],
            hash_token(token),
            csrf_token,
            expires_at
        ))

    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=SESSION_HOURS * 3600,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="strict",
        path="/"
    )

    return {
        "username": admin["username"],
        "csrf_token": csrf_token
    }


@app.get("/api/admin/session")
def admin_session(
    admin=Depends(require_admin)
):
    return {
        "authenticated": True,
        "username": admin["username"],
        "csrf_token": admin["csrf_token"]
    }


@app.post("/api/admin/logout")
def admin_logout(
    request: Request,
    response: Response,
    admin=Depends(require_admin)
):
    token = request.cookies.get(COOKIE_NAME)

    with database() as db:
        db.execute("""
            DELETE FROM login_sessions
            WHERE token_hash = ?
        """, (hash_token(token),))

    response.delete_cookie(
        key=COOKIE_NAME,
        path="/"
    )

    return {"message": "Sessão encerrada."}


# ==========================================
# CONSULTAR ATENDIMENTOS
# ==========================================

@app.get("/api/admin/orders/{order_id}/pix")
def stored_pix(order_id: int, response: Response, admin=Depends(require_admin)):
    response.headers["Cache-Control"] = "no-store"
    with database() as db:
        row = db.execute("""
            SELECT p.png FROM public_pix p JOIN orders o ON o.id = p.order_id
            WHERE o.id = ? AND o.status = 'PENDING'
        """, (order_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Não há Pix pendente para este atendimento.")
    return {"pix_qr_data_url": pix.data_url(row["png"])}


@app.get("/api/admin/orders")
def admin_orders(admin=Depends(require_admin), page: int = Query(1, ge=1, le=1000000000)):
    with database() as db:
        db.execute("BEGIN")
        counts = db.execute("""
            SELECT
                COUNT(*) AS total,
                COALESCE(SUM(CASE WHEN status = 'PAID'
                    THEN total_cents ELSE 0 END), 0) AS received_cents,
                SUM(CASE WHEN status = 'PAID'
                    THEN 1 ELSE 0 END) AS paid,
                SUM(CASE WHEN status != 'PAID'
                    THEN 1 ELSE 0 END) AS pending
            FROM orders
            WHERE status IN ('PENDING', 'NEEDS_REVIEW', 'PAID')
        """).fetchone()

        pages = max(1, ((counts["pending"] or 0) + PAGE_SIZE - 1) // PAGE_SIZE)
        page = min(page, pages)
        rows = db.execute("""
            SELECT o.*, p.txid FROM orders o LEFT JOIN public_pix p ON p.order_id = o.id
            WHERE o.status IN ('PENDING', 'NEEDS_REVIEW')
            ORDER BY o.id DESC LIMIT ? OFFSET ?
        """, (PAGE_SIZE, (page - 1) * PAGE_SIZE)).fetchall()
        items = items_by_order(db, rows)
        orders = [
            {**serialize_order(db, row, items[row["id"]]), "txid": row["txid"]}
            for row in rows
        ]

    return {
        "page": page, "pages": pages,
        "orders": orders,
        "summary": {
            "total": counts["total"] or 0,
            "received_cents": counts["received_cents"],
            "paid": counts["paid"] or 0,
            "pending": counts["pending"] or 0
        }
    }


# ==========================================
# AJUSTAR O VALOR FINAL
# ==========================================

@app.patch("/api/admin/orders/{order_id}/amount")
def update_order_amount(
    order_id: int,
    data: AmountUpdate,
    admin=Depends(require_admin)
):
    new_cents = decimal_to_cents(data.amount)

    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        order = get_order_or_404(db, order_id)
        if db.execute("SELECT 1 FROM public_pix WHERE order_id = ?", (order_id,)).fetchone():
            raise HTTPException(409, "Este atendimento já possui Pix com valor definido.")

        if order["status"] not in ("PENDING", "NEEDS_REVIEW"):
            raise HTTPException(
                status_code=409,
                detail="Atendimento encerrado. Não é possível alterar o valor."
            )

        minimum = db.execute("""
            SELECT COALESCE(SUM(price_cents), 0)
            FROM order_items
            WHERE order_id = ?
        """, (order_id,)).fetchone()[0]

        if new_cents < minimum:
            raise HTTPException(
                status_code=422,
                detail=(
                    "O valor não pode ser menor que "
                    "a soma dos preços-base dos serviços."
                )
            )

        db.execute("""
            UPDATE orders
            SET total_cents = ?,
                status = 'PENDING'
            WHERE id = ?
        """, (new_cents, order_id))

        updated = get_order_or_404(db, order_id)
        result = serialize_order(db, updated)

    return result


# ==========================================
# CONFIRMAR RECEBIMENTO MANUAL
# ==========================================

def normalize_reference(value):
    return "".join(unicodedata.normalize("NFKC", value).split()).upper()


@app.post("/api/admin/orders/{order_id}/confirm")
def confirm_payment(order_id: int, data: PaymentConfirmation, admin=Depends(require_admin)):
    if not data.receipt_verified:
        raise HTTPException(422, "Confirme a conferência do recebimento na conta bancária.")
    reference = normalize_reference(data.bank_reference or "") or None
    if reference and not re.fullmatch(r"[A-Z0-9][A-Z0-9._/-]{2,149}", reference):
        raise HTTPException(422, "Informe uma referência bancária válida.")

    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        order = get_order_or_404(db, order_id)
        if order["status"] != "PENDING":
            raise HTTPException(409, "Somente atendimentos pendentes podem ser confirmados.")

        if order["total_cents"] != data.expected_total_cents:
            raise HTTPException(409, "Valor alterado. Confira novamente antes de confirmar.",
                                headers={"X-Checkout-Conflict": "amount"})

        # Inclui referências legadas sem alterar nem consolidar duplicatas antigas.
        db.create_function("normalized_ref", 1, normalize_reference)
        if reference is not None and db.execute("""
            SELECT 1 FROM orders
            WHERE bank_reference IS NOT NULL AND normalized_ref(bank_reference) = ?
            LIMIT 1
        """, (reference,)).fetchone():
            raise HTTPException(409, "Referência bancária já utilizada.")

        db.execute("""
            UPDATE orders SET status = 'PAID', paid_at = ?, bank_reference = ?, confirmed_by = ?
            WHERE id = ? AND status = 'PENDING'
        """, (now_text(), reference, admin["username"], order_id))
        return serialize_order(db, get_order_or_404(db, order_id))


@app.post("/api/admin/orders/{order_id}/reject")
def reject_order(order_id: int, admin=Depends(require_admin)):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        get_order_or_404(db, order_id)
        changed = db.execute("""
            UPDATE orders SET status = 'REJECTED', rejected_at = ?, rejected_by = ?
            WHERE id = ? AND status IN ('PENDING', 'NEEDS_REVIEW')
        """, (now_text(), admin["username"], order_id))
        if not changed.rowcount:
            raise HTTPException(409, "Este atendimento já foi encerrado.")
        return {"id": order_id, "status": "REJECTED"}


@app.get("/api/admin/payments")
def payment_history(page: int = Query(1, ge=1, le=1000000000), admin=Depends(require_admin)):
    with database() as db:
        db.execute("BEGIN")
        total = db.execute("SELECT COUNT(*) FROM orders WHERE status = 'PAID'").fetchone()[0]
        rows = db.execute("""
            SELECT * FROM orders WHERE status = 'PAID'
            ORDER BY paid_at DESC, id DESC LIMIT ? OFFSET ?
        """, (PAGE_SIZE, (page - 1) * PAGE_SIZE)).fetchall()
        items = items_by_order(db, rows)
        return {
            "payments": [serialize_order(db, row, items[row["id"]]) for row in rows],
            "page": page, "pages": max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE), "total": total
        }


# ==========================================
# SERVIR O FRONTEND
# ==========================================

app.mount(
    "/css",
    StaticFiles(directory=PROJECT_DIR / "css"),
    name="css"
)

app.mount(
    "/js",
    StaticFiles(directory=PROJECT_DIR / "js"),
    name="js"
)

app.mount(
    "/imgs",
    StaticFiles(directory=PROJECT_DIR / "imgs"),
    name="imgs"
)


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(PROJECT_DIR / "index.html")


@app.get("/admin.html", include_in_schema=False)
def admin_page():
    return FileResponse(PROJECT_DIR / "admin.html")
