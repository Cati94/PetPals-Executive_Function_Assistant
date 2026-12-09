"""Utilitários de encriptação autenticada (Fernet/AES) para dados em repouso."""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import Text
from sqlalchemy.types import TypeDecorator

from app.core.config import settings
from app.core.logger import logger

ENCRYPTION_PREFIX = "enc::"
DEFAULT_KEY_PATH = Path("data/.encryption.key")
DEFAULT_SECRET_PATH = Path("data/.secret.key")

_cached_fernet: Fernet | None = None
_cached_key_source: str | None = None


def reset_crypto_cache() -> None:
    """Limpa o cache em memória (útil para testes com chaves isoladas)."""
    global _cached_fernet, _cached_key_source
    _cached_fernet = None
    _cached_key_source = None


def _resolve_fernet_key() -> bytes:
    env_key = (
        os.environ.get("PETPALS_ENCRYPTION_KEY")
        or settings.PETPALS_ENCRYPTION_KEY
        or ""
    ).strip()
    if env_key:
        return env_key.encode("utf-8")

    DEFAULT_KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DEFAULT_KEY_PATH.exists():
        return DEFAULT_KEY_PATH.read_text(encoding="utf-8").strip().encode("utf-8")

    generated = Fernet.generate_key()
    DEFAULT_KEY_PATH.write_text(generated.decode("utf-8"), encoding="utf-8")
    try:
        os.chmod(DEFAULT_KEY_PATH, 0o600)
    except OSError:
        pass
    logger.warning(
        "PETPALS_ENCRYPTION_KEY não definida; foi gerada uma chave local em "
        f"{DEFAULT_KEY_PATH}. Faz backup desta chave antes de migrar de servidor."
    )
    return generated


def get_fernet() -> Fernet:
    """Devolve uma instância Fernet pronta a cifrar e decifrar."""
    global _cached_fernet, _cached_key_source
    env_key = (
        os.environ.get("PETPALS_ENCRYPTION_KEY")
        or settings.PETPALS_ENCRYPTION_KEY
        or ""
    ).strip()
    source_marker = env_key or str(DEFAULT_KEY_PATH.resolve())

    if _cached_fernet is None or _cached_key_source != source_marker:
        key_bytes = _resolve_fernet_key()
        _cached_fernet = Fernet(key_bytes)
        _cached_key_source = source_marker
    return _cached_fernet


def get_or_create_secret_key() -> str:
    """Obtém a secret key do Flask ou gera uma localmente sem usar fallback fraco."""
    env_secret = (
        os.environ.get("PETPALS_SECRET_KEY")
        or settings.PETPALS_SECRET_KEY
        or ""
    ).strip()
    if env_secret:
        return env_secret

    DEFAULT_SECRET_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DEFAULT_SECRET_PATH.exists():
        stored = DEFAULT_SECRET_PATH.read_text(encoding="utf-8").strip()
        if stored:
            return stored

    generated = secrets.token_urlsafe(48)
    DEFAULT_SECRET_PATH.write_text(generated, encoding="utf-8")
    try:
        os.chmod(DEFAULT_SECRET_PATH, 0o600)
    except OSError:
        pass
    return generated


def encrypt_text(value: str | None) -> str | None:
    """Cifra texto em claro com Fernet e prefixo identificador."""
    if value is None:
        return None
    if value == "":
        return ""
    if value.startswith(ENCRYPTION_PREFIX):
        return value

    token = get_fernet().encrypt(value.encode("utf-8")).decode("utf-8")
    return f"{ENCRYPTION_PREFIX}{token}"


def decrypt_text(value: str | None) -> str | None:
    """Decifra texto cifrado; mantém compatibilidade com texto simples legado."""
    if value is None:
        return None
    if value == "":
        return ""
    if not value.startswith(ENCRYPTION_PREFIX):
        return value

    token = value[len(ENCRYPTION_PREFIX):].encode("utf-8")
    try:
        return get_fernet().decrypt(token).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError(
            "Não foi possível decifrar os dados (chave incorreta ou token corrompido)."
        ) from exc


class EncryptedString(TypeDecorator):
    """Coluna SQLAlchemy que cifra texto automaticamente ao gravar na BD."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return encrypt_text(str(value))

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return decrypt_text(value)


class EncryptedStringList(TypeDecorator):
    """Coluna SQLAlchemy que serializa list[str] em JSON cifrado."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            value = []
        serialized = json.dumps(list(value), ensure_ascii=False)
        return encrypt_text(serialized)

    def process_result_value(self, value, dialect):
        if not value:
            return []
        plain = decrypt_text(value)
        if not plain:
            return []
        data = json.loads(plain)
        return list(data) if isinstance(data, list) else []
