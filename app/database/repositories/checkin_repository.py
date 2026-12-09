"""Operações sobre a tabela CheckIn."""

from datetime import datetime, time

from sqlalchemy import desc, select

from app.database.models import CheckIn
from app.database.session import get_session


class CheckInRepository:
    """Repositório para guardar e consultar check-ins de estado."""

    def create(
        self,
        energy: int,
        mood: int,
        focus: int,
        user_id: int,
    ) -> CheckIn:
        """Cria e guarda um novo check-in."""
        entry = CheckIn(
            user_id=user_id,
            energy=energy,
            mood=mood,
            focus=focus,
        )
        with get_session() as session:
            session.add(entry)
            session.commit()
            session.refresh(entry)
            return entry

    def get_latest_today(self, user_id: int) -> CheckIn | None:
        """Devolve o check-in mais recente registado hoje para o utilizador."""
        start_of_day = datetime.combine(datetime.now().date(), time.min)
        with get_session() as session:
            stmt = (
                select(CheckIn)
                .where(
                    CheckIn.user_id == user_id,
                    CheckIn.created_at >= start_of_day,
                )
                .order_by(desc(CheckIn.created_at), desc(CheckIn.id))
                .limit(1)
            )
            return session.scalar(stmt)

    def list_recent(self, user_id: int, limit: int = 10) -> list[CheckIn]:
        """Lista os check-ins mais recentes do utilizador."""
        with get_session() as session:
            stmt = (
                select(CheckIn)
                .where(CheckIn.user_id == user_id)
                .order_by(desc(CheckIn.created_at), desc(CheckIn.id))
                .limit(limit)
            )
            return list(session.scalars(stmt).all())
