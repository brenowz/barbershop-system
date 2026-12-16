"""Executa as suítes em um cluster novo, local, sem ler .env."""
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
from unittest.mock import patch

import psycopg
import create_admin
import migrate
import storage


def verify_constraints(database):
    with database() as db:
        assert db.execute("SELECT current_user AS role").fetchone()["role"] == "mauro_app"
        for change in ("status='PAID'", "status='REJECTED'", "bank_reference='ABC'",
                       "paid_at=now()", "rejected_by='um'", "confirmed_by='um'",
                       "status='PAID', paid_at=now(), confirmed_by=' '",
                       "status='REJECTED', rejected_at=created_at - interval '1 day', rejected_by='dois'",
                       "status='PAID', paid_at=now(), confirmed_by='um', rejected_at=now()"):
            try:
                with db.transaction():
                    db.execute("UPDATE orders SET " + change + " WHERE id=2")
            except psycopg.errors.CheckViolation as exc:
                assert exc.diag.constraint_name == "orders_financial_state"
            else:
                raise AssertionError(change)
    print("OK: nove estados incoerentes recusados via SQL direto")


def snapshot(database):
    with database() as db:
        return [
            db.execute("SELECT * FROM orders ORDER BY id").fetchall(),
            db.execute("SELECT * FROM order_items ORDER BY id").fetchall(),
            db.execute("SELECT * FROM public_pix ORDER BY order_id").fetchall(),
            db.execute("SELECT sequencename,last_value FROM pg_sequences WHERE schemaname='mauro' ORDER BY 1").fetchall(),
        ]


def run(root):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    password = secrets.token_hex(24)
    pwfile = root / "password"
    pwfile.write_text(password)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PG", "PIX_", "DATABASE_"))}
    env.update(PGHOST="127.0.0.1", PGPORT=port, PGUSER="fixture", PGPASSWORD=password,
               APP_ENV="development", COOKIE_SECURE="false", TRUSTED_PROXY_CIDRS="",
               MAURO_TEST_URL=f"postgresql://fixture:{password}@127.0.0.1:{port}/fixture")

    def command(*args, check=True):
        return subprocess.run(args, env=env, check=check, cwd=root).returncode

    command("initdb", "-D", "data", "-A", "scram-sha-256", "-U", "fixture",
            "--pwfile", pwfile, "-E", "UTF8", "--locale=C")
    pwfile.unlink()

    def start():
        command("pg_ctl", "-D", "data", "-l", "pg.log", "-o", f"-p {port} -h 127.0.0.1", "-w", "start")

    def stop():
        command("pg_ctl", "-D", "data", "-w", "stop")

    start()
    failed = []
    try:
        app_password = secrets.token_hex(24)
        owner = storage.factory(env["MAURO_TEST_URL"].rsplit("/", 1)[0] + "/postgres", False)
        with owner() as db:
            db.execute(psycopg.sql.SQL(
                "CREATE ROLE mauro_app LOGIN NOINHERIT CONNECTION LIMIT 6 PASSWORD {}"
            ).format(psycopg.sql.Literal(app_password)))
        suites = ("login", "pix", "manual", "payments", "priority", "public", "admin_browser")
        for name in (() if "--integration-only" in sys.argv else suites):
            command("createdb", "fixture")
            print("Teste", name, flush=True)
            args = ["--browser"] if name == "public" else []
            if command(sys.executable, Path(__file__).with_name(f"test_{name}.py"), *args, check=False):
                failed.append(name)
            command("dropdb", "fixture")
        command("createdb", "fixture")
        database = storage.factory(env["MAURO_TEST_URL"], False)
        migrate.migrate(database)
        with database() as db:
            db.execute("GRANT INSERT ON admins TO PUBLIC")
        migrate.migrate(database)
        for user in ("um", "dois", "um"):
            with patch("builtins.input", return_value=user), patch("create_admin.getpass", return_value=password):
                create_admin.create_admin(database)
        with database() as db:
            rows = db.execute("SELECT password_hash FROM admins").fetchall()
            assert len(rows) == 2 and all(create_admin.HASHER.verify(r["password_hash"], password) for r in rows)
            db.execute("SET LOCAL ROLE mauro_app")
            assert not db.execute("SELECT has_table_privilege('admins','INSERT') AS allowed").fetchone()["allowed"]
            db.execute("INSERT INTO orders(customer_name,total_cents,status,created_at) VALUES ('Teste',1200,'PENDING',now())")
            db.execute("UPDATE orders SET status='PAID',paid_at=now(),confirmed_by='um' WHERE id=1")
        # Processos independentes usam o mesmo banco e a mesma chave.
        app_url = f"postgresql://mauro_app:{app_password}@127.0.0.1:{port}/fixture"
        env.update(DATABASE_URL=app_url, TEST_ADMIN_PASSWORD=password, PYTHON_DOTENV_DISABLED="1",
                   PIX_KEY="teste@example.com", PIX_RECEIVER_NAME="Teste", PIX_RECEIVER_CITY="Teste")
        def probe(expected):
            command(sys.executable, Path(__file__).with_name("probe.py"), str(expected))

        probe(201)
        probe(200)
        stop()
        try:
            probe(503)
            with database():
                raise AssertionError("Conexão inesperada")
        except psycopg.OperationalError:
            pass
        finally:
            start()
        probe(200)
        with database() as db:
            assert db.execute("SELECT status FROM orders WHERE id=1").fetchone()["status"] == "PAID"
        verify_constraints(storage.factory(app_url, False))
        probe("stress")
        before = snapshot(database)
        assert len(before[0]) == 156 and len(before[1]) == 3 and len(before[2]) == 155
        assert len({r["txid"] for r in before[2]}) == 155
        from test_pix import decode_v8_m
        for row in before[2]:
            if row["payload"]:
                assert decode_v8_m(row["png"]) == row["payload"]
        command("pg_dump", "-Fc", "-n", "mauro", "-f", "backup.dump", "fixture")
        command("createdb", "restored")
        command("pg_restore", "-e", "-1", "--no-owner", "--no-acl", "-d", "restored", "backup.dump")
        restored = storage.factory(env["MAURO_TEST_URL"].rsplit("/", 1)[0] + "/restored", False)
        migrate.migrate(restored)
        assert before == snapshot(restored)
        probe("new")
        env["DATABASE_URL"] = app_url.rsplit("/", 1)[0] + "/restored"
        probe(200)
        assert before == snapshot(restored)
        probe("new")
        first, second = snapshot(database), snapshot(restored)
        assert first[0][-1]["id"] == second[0][-1]["id"] == 157
        assert first[1][-1]["id"] == second[1][-1]["id"] == 4
        assert first[2][-1]["txid"] != second[2][-1]["txid"]
        print("OK: sequências, itens, PNG, payload e TXIDs distintos com o mesmo ID")
        with restored() as db:
            assert db.execute("SELECT count(*) FROM admins").fetchone()["count"] == 2
            assert db.execute("SELECT sum(total_cents) AS received FROM orders WHERE status='PAID'").fetchone()["received"] == 2400
        print("OK: migração, contas, permissões, indisponibilidade, recuperação e restauração")
    finally:
        stop()
    if failed:
        raise SystemExit(f"Falhas: {failed}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        run(Path(temp))
