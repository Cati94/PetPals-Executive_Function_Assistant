"""Operações sobre a tabela CareReminder."""

from datetime import datetime, timedelta

from sqlalchemy import select

from app.database.models import CareReminder
from app.database.session import get_session


class CareReminderRepository:
    """Repositório para recordatórios de autocuidado com intervalos flexíveis."""

    def list_all(self, user_id: int) -> list[CareReminder]:
        """Lista todos os recordatórios do utilizador ordenados por criação."""
        with get_session() as session:
            stmt = (
                select(CareReminder)
                .where(CareReminder.user_id == user_id)
                .order_by(CareReminder.created_at, CareReminder.id)
            )
            return list(session.scalars(stmt).all())

    def get_by_id(
        self,
        reminder_id: int,
        user_id: int | None = None,
    ) -> CareReminder | None:
        """Obtém um recordatório pelo ID (e opcionalmente pelo dono)."""
        with get_session() as session:
            stmt = select(CareReminder).where(CareReminder.id == reminder_id)
            if user_id is not None:
                stmt = stmt.where(CareReminder.user_id == user_id)
            return session.scalar(stmt)

    def create(
        self,
        title: str,
        interval_minutes: int,
        user_id: int,
        gentle_message: str = "",
        active: bool = True,
        last_completed_at: datetime | None = None,
    ) -> CareReminder:
        """Cria e guarda um novo recordatório."""
        now = last_completed_at or datetime.now()
        reminder = CareReminder(
            user_id=user_id,
            title=title,
            gentle_message=gentle_message,
            interval_minutes=interval_minutes,
            active=active,
            last_completed_at=now,
        )
        with get_session() as session:
            session.add(reminder)
            session.commit()
            session.refresh(reminder)
            return reminder

    def update(
        self,
        reminder_id: int,
        title: str,
        interval_minutes: int,
        gentle_message: str = "",
        user_id: int | None = None,
    ) -> CareReminder | None:
        """Atualiza título, mensagem e intervalo de um recordatório."""
        with get_session() as session:
            stmt = select(CareReminder).where(CareReminder.id == reminder_id)
            if user_id is not None:
                stmt = stmt.where(CareReminder.user_id == user_id)
            reminder = session.scalar(stmt)
            if reminder is None:
                return None

            reminder.title = title
            reminder.interval_minutes = interval_minutes
            reminder.gentle_message = gentle_message
            session.commit()
            session.refresh(reminder)
            return reminder

    def toggle_active(
        self,
        reminder_id: int,
        user_id: int | None = None,
    ) -> CareReminder | None:
        """Pausa ou retoma um recordatório."""
        with get_session() as session:
            stmt = select(CareReminder).where(CareReminder.id == reminder_id)
            if user_id is not None:
                stmt = stmt.where(CareReminder.user_id == user_id)
            reminder = session.scalar(stmt)
            if reminder is None:
                return None

            reminder.active = not reminder.active
            if reminder.active:
                reminder.snoozed_until = None
            session.commit()
            session.refresh(reminder)
            return reminder

    def delete(
        self,
        reminder_id: int,
        user_id: int | None = None,
    ) -> bool:
        """Remove um recordatório pelo ID."""
        with get_session() as session:
            stmt = select(CareReminder).where(CareReminder.id == reminder_id)
            if user_id is not None:
                stmt = stmt.where(CareReminder.user_id == user_id)
            reminder = session.scalar(stmt)
            if reminder is None:
                return False

            session.delete(reminder)
            session.commit()
            return True

    def mark_done(
        self,
        reminder_id: int,
        now: datetime | None = None,
        user_id: int | None = None,
    ) -> CareReminder | None:
        """Regista que o cuidado foi feito agora e reinicia o intervalo."""
        completed_at = now or datetime.now()
        with get_session() as session:
            stmt = select(CareReminder).where(CareReminder.id == reminder_id)
            if user_id is not None:
                stmt = stmt.where(CareReminder.user_id == user_id)
            reminder = session.scalar(stmt)
            if reminder is None:
                return None

            reminder.last_completed_at = completed_at
            reminder.snoozed_until = None
            session.commit()
            session.refresh(reminder)
            return reminder

    def snooze(
        self,
        reminder_id: int,
        minutes: int = 20,
        now: datetime | None = None,
        user_id: int | None = None,
    ) -> CareReminder | None:
        """Adia o recordatório por um intervalo gentil."""
        base_time = now or datetime.now()
        with get_session() as session:
            stmt = select(CareReminder).where(CareReminder.id == reminder_id)
            if user_id is not None:
                stmt = stmt.where(CareReminder.user_id == user_id)
            reminder = session.scalar(stmt)
            if reminder is None:
                return None

            reminder.snoozed_until = base_time + timedelta(minutes=minutes)
            session.commit()
            session.refresh(reminder)
            return reminder

    @staticmethod
    def next_due_at(reminder: CareReminder) -> datetime:
        """Calcula o próximo momento em que o recordatório fica devido."""
        interval_due = reminder.last_completed_at + timedelta(
            minutes=reminder.interval_minutes
        )
        if reminder.snoozed_until and reminder.snoozed_until > interval_due:
            return reminder.snoozed_until
        return interval_due

    def get_due_reminder(
        self,
        user_id: int,
        now: datetime | None = None,
    ) -> CareReminder | None:
        """Devolve apenas 1 recordatório devido (o que espera há mais tempo)."""
        current_time = now or datetime.now()
        reminders = [r for r in self.list_all(user_id=user_id) if r.active]
        due: list[tuple[datetime, CareReminder]] = []

        for reminder in reminders:
            due_at = self.next_due_at(reminder)
            if current_time >= due_at:
                due.append((due_at, reminder))

        if not due:
            return None

        due.sort(key=lambda item: (item[0], item[1].id))
        return due[0][1]
