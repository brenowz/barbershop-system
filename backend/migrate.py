from pathlib import Path

import psycopg

import storage


def migrate(database):
    with database() as db:
        db.execute("SELECT pg_advisory_xact_lock(500)")
        db.execute("CREATE SCHEMA IF NOT EXISTS mauro")
        db.execute("REVOKE ALL ON SCHEMA mauro FROM PUBLIC")
        db.execute("SET LOCAL search_path = mauro")
        db.execute("CREATE TABLE IF NOT EXISTS schema_versions (version text PRIMARY KEY)")
        for path in sorted(Path(__file__).with_name("migrations").glob("*.sql")):
            if not db.execute("SELECT 1 FROM schema_versions WHERE version=%s",
                              (path.name,)).fetchone():
                db.execute(path.read_text(encoding="utf-8"))
                db.execute("INSERT INTO schema_versions VALUES (%s)", (path.name,))
        db.execute("""
            REVOKE ALL ON ALL TABLES IN SCHEMA mauro FROM PUBLIC;
            REVOKE ALL ON ALL SEQUENCES IN SCHEMA mauro FROM PUBLIC;
            GRANT USAGE ON SCHEMA mauro TO mauro_app;
            GRANT SELECT ON admins TO mauro_app;
            GRANT SELECT, INSERT ON orders, order_items, public_pix TO mauro_app;
            GRANT UPDATE(total_cents,status,paid_at,bank_reference,confirmed_by,
                         rejected_at,rejected_by) ON orders TO mauro_app;
            GRANT SELECT, INSERT, DELETE ON login_sessions, public_issues, login_failures TO mauro_app;
            GRANT UPDATE(expires_at) ON login_failures TO mauro_app
        """)
        # As funções has_* incluem privilégios herdados e concedidos a PUBLIC.
        unsafe = db.execute("""
            SELECT has_schema_privilege('mauro_app', 'mauro', 'CREATE')
                OR has_schema_privilege('mauro_app', 'public', 'CREATE')
                OR has_any_column_privilege('mauro_app', 'admins', 'INSERT, UPDATE')
                OR has_any_column_privilege('mauro_app', 'schema_versions', 'INSERT, UPDATE')
                OR has_any_column_privilege('mauro_app', 'public_pix', 'UPDATE')
                OR has_any_column_privilege('mauro_app', 'order_items', 'UPDATE')
                OR EXISTS (
                    SELECT FROM pg_class WHERE relnamespace = 'mauro'::regnamespace
                    AND relkind = 'r' AND has_table_privilege('mauro_app', oid, 'TRUNCATE')
                )
                OR EXISTS (
                    SELECT FROM unnest(ARRAY['admins','orders','order_items','public_pix','schema_versions']) t
                    WHERE has_table_privilege('mauro_app', t, 'DELETE')
                ) AS unsafe
        """).fetchone()["unsafe"]
        if unsafe:
            raise RuntimeError("Revise privilégios efetivos de mauro_app, inclusive PUBLIC.")
        if not db.execute("""
            SELECT convalidated FROM pg_constraint
            WHERE conrelid='mauro.orders'::regclass AND conname='orders_financial_state'
        """).fetchone()["convalidated"]:
            print("Atenção: concilie o histórico antes de validar orders_financial_state.")


if __name__ == "__main__":
    try:
        migrate(storage.maintenance())
        print("Migrações concluídas.")
    except psycopg.Error:
        raise SystemExit("Falha na migração. Verifique conexão, papel e permissões.") from None
