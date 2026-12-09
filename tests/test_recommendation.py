"""Testes para check-ins, recomendação adaptativa e rotas web de avaliação."""

from datetime import datetime, timedelta
import re

from cryptography.fernet import Fernet
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.core.crypto as crypto_module
import app.database.database as db_module
import app.database.session as session_module
from app.api.web import app as flask_app
from app.database.models import Base, CheckIn, EnergyLevel, Priority, TaskStatus
from app.database.repositories.checkin_repository import CheckInRepository
from app.database.repositories.task_repository import TaskRepository
from app.database.repositories.user_repository import UserRepository
from app.services.recommendation_service import RecommendationService
from app.user.user_state import Energy, Focus, Mood, UserState


def _extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


@pytest.fixture()
def isolated_db(tmp_path, monkeypatch):
    """Configura BD isolada e chave Fernet temporária para testes."""
    db_file = tmp_path / "test_petpals.db"
    test_engine = create_engine(f"sqlite:///{db_file}", echo=False)
    TestSessionLocal = sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
    )
    Base.metadata.create_all(bind=test_engine)

    monkeypatch.setenv("PETPALS_ENCRYPTION_KEY", Fernet.generate_key().decode())
    crypto_module.reset_crypto_cache()
    monkeypatch.setattr(db_module, "engine", test_engine)
    monkeypatch.setattr(session_module, "SessionLocal", TestSessionLocal)
    yield TestSessionLocal
    crypto_module.reset_crypto_cache()
    test_engine.dispose()


def test_checkin_repository_returns_latest_from_today(isolated_db):
    user = UserRepository().create_user("ana", "segredo123")
    repo = CheckInRepository()

    with isolated_db() as session:
        yesterday = datetime.now() - timedelta(days=1)
        session.add(
            CheckIn(user_id=user.id, energy=5, mood=5, focus=5, created_at=yesterday)
        )
        session.commit()

    assert repo.get_latest_today(user_id=user.id) is None

    repo.create(energy=2, mood=2, focus=3, user_id=user.id)
    repo.create(energy=4, mood=3, focus=2, user_id=user.id)

    latest = repo.get_latest_today(user_id=user.id)
    assert latest is not None
    assert latest.energy == 4
    assert latest.mood == 3
    assert latest.focus == 2


def test_recommendation_prioritizes_gentle_and_short_on_low_mood_and_focus(isolated_db):
    user = UserRepository().create_user("ana", "segredo123")
    task_repo = TaskRepository()
    heavy = task_repo.create(
        title="Refatorar arquitetura complexa",
        user_id=user.id,
        priority=Priority.HIGH,
        energy_level=EnergyLevel.HIGH,
        estimated_minutes=90,
        context="programming",
    )
    gentle_short = task_repo.create(
        title="Preparar chá e organizar mesa",
        user_id=user.id,
        priority=Priority.MEDIUM,
        energy_level=EnergyLevel.LOW,
        estimated_minutes=10,
        context="personal",
    )

    state = UserState(
        energy=Energy.LOW,
        mood=Mood.VERY_BAD,
        focus=Focus.VERY_LOW,
    )
    result = RecommendationService().recommend([heavy, gentle_short], state)

    assert result is not None
    assert result.task.id == gentle_short.id
    assert result.context.breaks is True
    assert result.soft_note is not None
    assert "humor baixo" in result.reason or "pouca energia" in result.reason


def test_recommendation_keeps_in_progress_task_when_compatible(isolated_db):
    user = UserRepository().create_user("ana", "segredo123")
    task_repo = TaskRepository()
    started = task_repo.create(
        title="Estudar capítulo 1",
        user_id=user.id,
        priority=Priority.LOW,
        energy_level=EnergyLevel.LOW,
        estimated_minutes=20,
        context="study",
    )
    task_repo.save_steps(started.id, ["Abrir caderno", "Ler 1 página"], user_id=user.id)
    started = task_repo.get_by_id(started.id, user_id=user.id)
    assert started.status == TaskStatus.IN_PROGRESS

    other = task_repo.create(
        title="Organizar ficheiros",
        user_id=user.id,
        priority=Priority.HIGH,
        energy_level=EnergyLevel.LOW,
        estimated_minutes=15,
        context="general",
    )

    state = UserState(energy=Energy.LOW, mood=Mood.NORMAL, focus=Focus.LOW)
    result = RecommendationService().recommend([other, started], state)

    assert result is not None
    assert result.task.id == started.id


def test_web_assessment_persists_and_loads_today_checkin(isolated_db):
    user_repo = UserRepository()
    user = user_repo.create_user("ana", "segredo123")
    user_repo.mark_reminders_configured(user.id)

    TaskRepository().create(
        title="Arrumar secretária",
        user_id=user.id,
        priority=Priority.MEDIUM,
        energy_level=EnergyLevel.LOW,
        estimated_minutes=15,
        context="personal",
    )

    flask_app.testing = True
    client = flask_app.test_client()
    csrf = _extract_csrf(client.get("/login").get_data(as_text=True))
    client.post(
        "/login",
        data={"csrf_token": csrf, "username": "ana", "password": "segredo123"},
        follow_redirects=True,
    )

    dash_csrf = _extract_csrf(client.get("/").get_data(as_text=True))
    resp = client.post(
        "/assessment",
        data={"csrf_token": dash_csrf, "energy": "2", "mood": "2", "focus": "2"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Arrumar secretária" in html
    assert "Sugestão: faz pequenas pausas" in html

    # Nova sessão autenticada carrega automaticamente o check-in de hoje da BD
    fresh_client = flask_app.test_client()
    csrf2 = _extract_csrf(fresh_client.get("/login").get_data(as_text=True))
    resp2 = fresh_client.post(
        "/login",
        data={"csrf_token": csrf2, "username": "ana", "password": "segredo123"},
        follow_redirects=True,
    )
    assert resp2.status_code == 200
    html2 = resp2.get_data(as_text=True)
    assert "Último check-in de hoje carregado automaticamente" in html2
    assert "Arrumar secretária" in html2
