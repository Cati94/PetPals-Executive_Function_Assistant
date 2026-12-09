"""
Configuração da base de dados do PetPals.
"""

import shutil
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings
from app.core.logger import logger


class Base(DeclarativeBase):
    """Classe base para todos os modelos."""

    pass


engine = create_engine(
    settings.DATABASE_URL,
    echo=False,
)


def _backup_legacy_sqlite_if_needed(target_engine) -> None:
    """Se existir um schema legado sem `users`, guarda backup e limpa para a 1.ª conta."""
    inspector = inspect(target_engine)
    tables = set(inspector.get_table_names())
    if not tables:
        return

    has_users = "users" in tables
    has_task_user_id = (
        "tasks" in tables
        and any(col["name"] == "user_id" for col in inspector.get_columns("tasks"))
    )
    if has_users and (has_task_user_id or "tasks" not in tables):
        return

    db_path_str = target_engine.url.database
    if db_path_str and db_path_str != ":memory:":
        db_path = Path(db_path_str)
        if db_path.exists():
            backup_dir = Path("backups")
            backup_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            backup_file = backup_dir / f"petpals-pre-auth-{stamp}.db"
            shutil.copy2(db_path, backup_file)
            logger.info(
                f"Base de dados anterior guardada em {backup_file} antes da criação "
                "do esquema encriptado com login."
            )

    Base.metadata.drop_all(bind=target_engine)


def initialize_database(target_engine=None) -> None:
    """Inicializa a base de dados e garante o esquema encriptado atualizado."""
    active_engine = target_engine or engine

    Path("data/database").mkdir(parents=True, exist_ok=True)

    # Importar modelos apenas aqui para registar todas as tabelas no metadata.
    import app.database.models  # noqa: F401

    _backup_legacy_sqlite_if_needed(active_engine)
    Base.metadata.create_all(bind=active_engine)
