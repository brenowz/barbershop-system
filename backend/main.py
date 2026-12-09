
import os
import sqlite3
import hashlib
import secrets

from pathlib import Path
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from contextlib import contextmanager

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from dotenv import load_dotenv

from fastapi import (
    FastAPI,
    HTTPException,
    Request,
    Response,
    Depends
)
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field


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

COOKIE_NAME = "mauro_admin_session"
SESSION_HOURS = 8

HASHER = PasswordHasher()

app = FastAPI(
    title="Mauro Cortes Barbershop API",
    version="0.4.0"
)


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
        "variable": True
    },
    "barba": {
        "name": "Barba",
        "price_cents": 1200,
        "variable": True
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
        "variable": True
    },
    "nevou": {
        "name": "Nevou",
        "price_cents": 9000,
        "variable": True
    },
    "corte-sobrancelha": {
        "name": "Corte Tesoura + Sobrancelha",
        "price_cents": 3500,
        "variable": False
    },
    "corte-pigmentacao": {
        "name": "Corte + Pigmentação",
        "price_cents": 3700,
        "variable": True
    }
}


# ==========================================
# MODELOS
# ==========================================

class OrderCreate(BaseModel):
    customer_name: str = Field(
        min_length=2,
        max_length=100
    )
    service_ids: list[str] = Field(
        min_length=1,
        max_length=30
    )


class LoginData(BaseModel):
    username: str
    password: str


class AmountUpdate(BaseModel):
    amount: Decimal = Field(gt=0)


class PaymentConfirmation(BaseModel):
    bank_reference: str = Field(
        min_length=3,
        max_length=150
    )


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


def initialize_database():
    with database() as db:
        # Tabelas já existentes: não apaga dados.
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
        columns = {
            row["name"]
            for row in db.execute(
                "PRAGMA table_info(orders)"
            ).fetchall()
        }

        new_columns = {
            "paid_at": "TEXT",
            "bank_reference": "TEXT",
            "confirmed_by": "TEXT"
        }

        for name, column_type in new_columns.items():
            if name not in columns:
                db.execute(
                    f"ALTER TABLE orders "
                    f"ADD COLUMN {name} {column_type}"
                )

        # Administradores
        db.execute("""
            CREATE TABLE IF NOT EXISTS admins (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL
            )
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


def serialize_order(db, order):
    items = db.execute("""
        SELECT
            service_id,
            service_name,
            price_cents
        FROM order_items
        WHERE order_id = ?
        ORDER BY id
    """, (order["id"],)).fetchall()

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
            "variable": service["variable"]
        }
        for service_id, service in CATALOG.items()
    ]


@app.post("/api/orders", status_code=201)
def create_order(order: OrderCreate):
    customer_name = order.customer_name.strip()

    if len(customer_name) < 2:
        raise HTTPException(
            status_code=422,
            detail="Informe um nome válido."
        )

    if len(set(order.service_ids)) != len(order.service_ids):
        raise HTTPException(
            status_code=422,
            detail="Não envie serviços repetidos."
        )

    for service_id in order.service_ids:
        if service_id not in CATALOG:
            raise HTTPException(
                status_code=422,
                detail=f"Serviço inválido: {service_id}"
            )

    total_cents = sum(
        CATALOG[service_id]["price_cents"]
        for service_id in order.service_ids
    )

    needs_review = any(
        CATALOG[service_id]["variable"]
        for service_id in order.service_ids
    )

    status = (
        "NEEDS_REVIEW"
        if needs_review
        else "PENDING"
    )

    created_at = now_text()

    with database() as db:
        cursor = db.execute("""
            INSERT INTO orders (
                customer_name,
                total_cents,
                status,
                created_at
            )
            VALUES (?, ?, ?, ?)
        """, (
            customer_name,
            total_cents,
            status,
            created_at
        ))

        order_id = cursor.lastrowid

        for service_id in order.service_ids:
            service = CATALOG[service_id]

            db.execute("""
                INSERT INTO order_items (
                    order_id,
                    service_id,
                    service_name,
                    price_cents
                )
                VALUES (?, ?, ?, ?)
            """, (
                order_id,
                service_id,
                service["name"],
                service["price_cents"]
            ))

    return {
        "id": order_id,
        "customer_name": customer_name,
        "total": total_cents / 100,
        "status": status,
        "pix_copy_paste": None,
        "pix_qr_data_url": None,
        "created_at": created_at
    }


# ==========================================
# LOGIN ADMINISTRATIVO
# ==========================================

@app.post("/api/admin/login")
def admin_login(data: LoginData, response: Response):
    with database() as db:
        admin = db.execute("""
            SELECT id, username, password_hash
            FROM admins
            WHERE username = ?
        """, (data.username.strip(),)).fetchone()

    if not admin:
        raise HTTPException(
            status_code=401,
            detail="Usuário ou senha incorretos."
        )

    try:
        HASHER.verify(
            admin["password_hash"],
            data.password
        )
    except (VerificationError, InvalidHashError):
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

@app.get("/api/admin/orders")
def admin_orders(
    admin=Depends(require_admin)
):
    with database() as db:
        rows = db.execute("""
            SELECT *
            FROM orders
            ORDER BY id DESC
            LIMIT 200
        """).fetchall()

        orders = [
            serialize_order(db, row)
            for row in rows
        ]

        counts = db.execute("""
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status = 'PAID'
                    THEN 1 ELSE 0 END) AS paid,
                SUM(CASE WHEN status != 'PAID'
                    THEN 1 ELSE 0 END) AS pending
            FROM orders
        """).fetchone()

    return {
        "orders": orders,
        "summary": {
            "total": counts["total"] or 0,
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
        order = get_order_or_404(db, order_id)

        if order["status"] == "PAID":
            raise HTTPException(
                status_code=409,
                detail="Não altere um atendimento já pago."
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

@app.post("/api/admin/orders/{order_id}/confirm")
def confirm_payment(
    order_id: int,
    data: PaymentConfirmation,
    admin=Depends(require_admin)
):
    reference = data.bank_reference.strip()

    if len(reference) < 3:
        raise HTTPException(
            status_code=422,
            detail="Informe uma referência bancária válida."
        )

    with database() as db:
        order = get_order_or_404(db, order_id)

        if order["status"] == "NEEDS_REVIEW":
            raise HTTPException(
                status_code=409,
                detail="Confirme primeiro o valor final."
            )

        if order["status"] == "PAID":
            raise HTTPException(
                status_code=409,
                detail="Este atendimento já foi confirmado."
            )

        db.execute("""
            UPDATE orders
            SET status = 'PAID',
                paid_at = ?,
                bank_reference = ?,
                confirmed_by = ?
            WHERE id = ? AND status = 'PENDING'
        """, (
            now_text(),
            reference,
            admin["username"],
            order_id
        ))

        updated = get_order_or_404(db, order_id)
        result = serialize_order(db, updated)

    return result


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
