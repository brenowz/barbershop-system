"""Conexões curtas. O Session pooler mantém as sessões físicas."""
import logging
import os
from contextlib import contextmanager
from threading import BoundedSemaphore
from time import monotonic
from urllib.parse import urlsplit

import psycopg
from psycopg.rows import dict_row

slots = BoundedSemaphore(4)


def factory(url, production=True, *, owner=False):
    try:
        parsed = urlsplit(url or "")
        if parsed.scheme not in ("postgres", "postgresql") or not parsed.hostname:
            raise ValueError
        if parsed.query or parsed.fragment or not parsed.username or not parsed.password:
            raise ValueError
        local = not production and parsed.hostname == "127.0.0.1"
        if production and not owner and parsed.username.split(".")[0] != "mauro_app":
            raise ValueError
        tls = {"sslmode": "disable"} if local else {
            "sslmode": "verify-full", "sslrootcert": os.environ["PGSSLROOTCERT"],
            "gssencmode": "disable",
        }
        if not local and not os.path.isfile(tls["sslrootcert"]):
            raise ValueError
        params = psycopg.conninfo.conninfo_to_dict(url)
    except (ValueError, KeyError, psycopg.Error):
        raise RuntimeError("Verifique DATABASE_URL, usuário e certificado PostgreSQL.") from None

    @contextmanager
    def database(*, probe=False):
        if not slots.acquire(timeout=0 if probe else 6):
            logging.getLogger("uvicorn.error").warning("postgres connection slots exhausted")
            raise psycopg.OperationalError("Limite de conexões")
        started = monotonic()
        phase = "connect"
        try:
            with psycopg.connect(**params, **tls, connect_timeout=2 if probe else 5, autocommit=True,
                                 prepare_threshold=None, row_factory=dict_row) as db:
                phase = "configure"
                db.execute("""
                    SET search_path = pg_catalog, mauro;
                    SET TIME ZONE 'UTC';
                    SET statement_timeout = '12s';
                    SET lock_timeout = '5s';
                    SET idle_in_transaction_session_timeout = '20s'
                """)
                phase = "transaction"
                with db.transaction():
                    if probe:
                        db.execute("SET LOCAL statement_timeout = '800ms'")
                    yield db
                    phase = "commit"
                phase = "close"
        except psycopg.OperationalError as exc:
            # Extrair somente categorias fixas. A mensagem libpq pode incluir dados privados.
            message = str(exc).lower()
            reason = next((label for fragment, label in (
                ("timeout", "timeout"), ("timed out", "timeout"),
                ("refused", "refused"), ("certificate", "tls"),
                ("authentication", "auth"), ("connection slots", "capacity"),
                ("closed", "closed"), ("reset", "reset"),
            ) if fragment in message), "other")
            logging.getLogger("uvicorn.error").warning(
                "postgres phase=%s reason=%s elapsed_ms=%d",
                phase, reason, (monotonic() - started) * 1000
            )
            raise
        finally:
            slots.release()
    return database


def maintenance():
    from getpass import getpass
    import sys
    if not sys.stdin.isatty():
        raise SystemExit("Use um terminal interativo.")
    return factory(getpass("URL PostgreSQL de manutenção (oculta): "), owner=True)
