"""
Modelos da base de dados do PetPals.
"""

from datetime import datetime
from enum import Enum

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
)
from sqlalchemy import Enum as SqlEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.crypto import EncryptedString, EncryptedStringList
from app.database.database import Base


# ==========================================================
# ENUMS
# ==========================================================

class Priority(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class EnergyLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class TaskStatus(str, Enum):
    TODO = "todo"
    IN_PROGRESS = "in_progress"
    DONE = "done"


class DetailMode(str, Enum):
    CALM = "calm"
    FULL = "full"


# ==========================================================
# SYSTEM INFO
# ==========================================================

class SystemInfo(Base):
    __tablename__ = "system_info"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(100), unique=True)
    value: Mapped[str] = mapped_column(String(255))


# ==========================================================
# USER
# ==========================================================

class User(Base):
    """Conta privada do utilizador com preferências de apresentação."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    detail_mode: Mapped[str] = mapped_column(
        String(20),
        default=DetailMode.FULL.value,
        nullable=False,
    )
    reminders_configured: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=datetime.now,
        nullable=False,
    )


# ==========================================================
# PROJECT
# ==========================================================

class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(EncryptedString, nullable=False)
    description: Mapped[str] = mapped_column(EncryptedString, default="", nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=datetime.now,
    )

    tasks = relationship(
        "Task",
        back_populates="project",
        cascade="all, delete-orphan",
    )


# ==========================================================
# TASK
# ==========================================================

class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(EncryptedString, nullable=False)
    description: Mapped[str] = mapped_column(EncryptedString, default="", nullable=False)

    priority: Mapped[Priority] = mapped_column(
        SqlEnum(Priority),
        default=Priority.MEDIUM,
    )

    energy_level: Mapped[EnergyLevel] = mapped_column(
        SqlEnum(EnergyLevel),
        default=EnergyLevel.MEDIUM,
    )

    estimated_minutes: Mapped[int] = mapped_column(Integer, default=30)
    context: Mapped[str] = mapped_column(String(100), default="general")

    status: Mapped[TaskStatus] = mapped_column(
        SqlEnum(TaskStatus),
        default=TaskStatus.TODO,
    )

    steps: Mapped[list[str]] = mapped_column(
        EncryptedStringList,
        default=list,
        nullable=False,
    )

    current_step: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=datetime.now,
    )

    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
    )

    project_id: Mapped[int | None] = mapped_column(
        ForeignKey("projects.id"),
        nullable=True,
    )

    project = relationship(
        "Project",
        back_populates="tasks",
    )


# ==========================================================
# CHECK-IN DIÁRIO
# ==========================================================

class CheckIn(Base):
    """Registo de energia, humor e foco do utilizador."""

    __tablename__ = "check_ins"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )
    energy: Mapped[int] = mapped_column(Integer, nullable=False)
    mood: Mapped[int] = mapped_column(Integer, nullable=False)
    focus: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=datetime.now,
        nullable=False,
    )


# ==========================================================
# RECORDATÓRIOS DE AUTOCUIDADO
# ==========================================================

class CareReminder(Base):
    """Recordatório gentil de autocuidado (água, comida, pausas, etc.)."""

    __tablename__ = "care_reminders"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(EncryptedString, nullable=False)
    gentle_message: Mapped[str] = mapped_column(
        EncryptedString,
        default="",
        nullable=False,
    )
    interval_minutes: Mapped[int] = mapped_column(Integer, default=120, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_completed_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=datetime.now,
        nullable=False,
    )
    snoozed_until: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=datetime.now,
        nullable=False,
    )
