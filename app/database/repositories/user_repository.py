"""Operações sobre contas privadas de utilizador."""

from sqlalchemy import func, select
from werkzeug.security import check_password_hash, generate_password_hash

from app.database.models import DetailMode, User
from app.database.session import get_session


class UserRepository:
    """Repositório para criação, autenticação e preferências do utilizador."""

    def count_users(self) -> int:
        """Devolve o número de contas registadas."""
        with get_session() as session:
            stmt = select(func.count()).select_from(User)
            return int(session.scalar(stmt) or 0)

    def get_by_id(self, user_id: int) -> User | None:
        """Obtém um utilizador ativo pelo ID."""
        with get_session() as session:
            user = session.get(User, user_id)
            if user is None or not user.active:
                return None
            return user

    def get_by_username(self, username: str) -> User | None:
        """Obtém um utilizador pelo nome (case-insensitive)."""
        normalized = username.strip().lower()
        with get_session() as session:
            stmt = select(User).where(func.lower(User.username) == normalized)
            return session.scalar(stmt)

    def create_user(
        self,
        username: str,
        password: str,
        detail_mode: str = DetailMode.FULL.value,
    ) -> User:
        """Cria uma nova conta com hash seguro da palavra-passe."""
        cleaned = username.strip()
        if not cleaned:
            raise ValueError("O nome de utilizador não pode ficar vazio.")
        if len(password) < 8:
            raise ValueError("A palavra-passe deve ter pelo menos 8 caracteres.")
        if detail_mode not in (DetailMode.CALM.value, DetailMode.FULL.value):
            detail_mode = DetailMode.FULL.value

        user = User(
            username=cleaned,
            password_hash=generate_password_hash(password),
            detail_mode=detail_mode,
        )
        with get_session() as session:
            session.add(user)
            session.commit()
            session.refresh(user)
            return user

    def verify_credentials(self, username: str, password: str) -> User | None:
        """Valida nome de utilizador e palavra-passe."""
        user = self.get_by_username(username)
        if user is None or not user.active:
            return None
        if not check_password_hash(user.password_hash, password):
            return None
        return user

    def update_detail_mode(self, user_id: int, detail_mode: str) -> User | None:
        """Atualiza o modo de detalhe ('calm' ou 'full')."""
        if detail_mode not in (DetailMode.CALM.value, DetailMode.FULL.value):
            return None
        with get_session() as session:
            user = session.get(User, user_id)
            if user is None:
                return None
            user.detail_mode = detail_mode
            session.commit()
            session.refresh(user)
            return user

    def mark_reminders_configured(self, user_id: int) -> None:
        """Assinala que o utilizador concluiu ou saltou a configuração de lembretes."""
        with get_session() as session:
            user = session.get(User, user_id)
            if user is None:
                return
            user.reminders_configured = True
            session.commit()

    def update_password(self, user_id: int, new_password: str) -> bool:
        """Atualiza a palavra-passe do utilizador."""
        if len(new_password) < 8:
            raise ValueError("A nova palavra-passe deve ter pelo menos 8 caracteres.")
        with get_session() as session:
            user = session.get(User, user_id)
            if user is None:
                return False
            user.password_hash = generate_password_hash(new_password)
            session.commit()
            return True
