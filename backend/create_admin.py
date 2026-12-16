from getpass import getpass

import psycopg
from argon2 import PasswordHasher
import storage

HASHER = PasswordHasher()


def create_admin(database):
    print("\n=== Mauro Cortes: criar administrador ===\n")

    username = input("Usuário: ").strip()

    if not username or len(username) > 80:
        print("Informe um usuário de até 80 caracteres.")
        return

    password = getpass("Senha (mínimo de 12 caracteres): ")

    confirmation = getpass("Confirme a senha: ")

    if len(password) < 12:
        print("A senha precisa ter pelo menos 12 caracteres.")
        return

    if password != confirmation:
        print("As senhas não coincidem.")
        return

    with database() as db:
        existing = db.execute(
            "SELECT id FROM admins WHERE username = %s",
            (username,)
        ).fetchone()

        if existing:
            print("Esse usuário já existe.")
            return

        db.execute("""
            INSERT INTO admins (username, password_hash) VALUES (%s, %s)
        """, (username, HASHER.hash(password)))

    print("\nAdministrador criado com sucesso!")


if __name__ == "__main__":
    try:
        create_admin(storage.maintenance())
    except psycopg.Error:
        raise SystemExit("Falha ao criar administrador.") from None
