"""Ferramenta CLI para gerir contas privadas do PetPals."""

from __future__ import annotations

import argparse
import getpass
import sys

from app.database.database import initialize_database
from app.database.repositories.user_repository import UserRepository


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gestão de contas privadas PetPals")
    subparsers = parser.add_subparsers(dest="command", required=True)

    create_cmd = subparsers.add_parser("create-user", help="Cria uma conta privada")
    create_cmd.add_argument("username", help="Nome de utilizador")

    reset_cmd = subparsers.add_parser(
        "reset-password",
        help="Atualiza a palavra-passe de uma conta existente",
    )
    reset_cmd.add_argument("username", help="Nome de utilizador")

    args = parser.parse_args(argv)
    initialize_database()
    repo = UserRepository()

    if args.command == "create-user":
        if repo.get_by_username(args.username) is not None:
            print(f"Erro: o utilizador '{args.username}' já existe.", file=sys.stderr)
            return 1
        password = getpass.getpass("Palavra-passe (mín. 8 caracteres): ")
        confirm = getpass.getpass("Confirmar palavra-passe: ")
        if password != confirm:
            print("Erro: as palavras-passe não coincidem.", file=sys.stderr)
            return 1
        repo.create_user(args.username, password)
        print(f"Conta '{args.username}' criada com sucesso.")
        return 0

    if args.command == "reset-password":
        user = repo.get_by_username(args.username)
        if user is None:
            print(f"Erro: utilizador '{args.username}' não encontrado.", file=sys.stderr)
            return 1
        password = getpass.getpass("Nova palavra-passe (mín. 8 caracteres): ")
        confirm = getpass.getpass("Confirmar nova palavra-passe: ")
        if password != confirm:
            print("Erro: as palavras-passe não coincidem.", file=sys.stderr)
            return 1
        repo.update_password(user.id, password)
        print(f"Palavra-passe de '{args.username}' atualizada.")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
