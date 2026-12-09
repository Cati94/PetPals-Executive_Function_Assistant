"""Testes para configuração inicial, banner e gestão de recordatórios."""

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
from app.database.models import Base
from app.database.repositories.reminder_repository import CareReminderRepository
from app.database.repositories.user_repository import UserRepository


def _extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


@pytest.fixture()
def isolated_db(tmp_path, monkeypatch):
    """Configura uma base de dados SQLite isolada para testes."""
    db_file = tmp_path / "test_reminders.db"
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


def _login_client(username: str = "ana", password: str = "segredo123"):
    flask_app.testing = True
    client = flask_app.test_client()
    csrf = _extract_csrf(client.get("/login").get_data(as_text=True))
    client.post(
        "/login",
        data={"csrf_token": csrf, "username": username, "password": password},
        follow_redirects=False,
    )
    return client


def test_first_visit_redirects_to_reminders_setup_and_saves_intervals(isolated_db):
    user = UserRepository().create_user("ana", "segredo123")
    client = _login_client()

    resp = client.get("/")
    assert resp.status_code == 302
    assert "/reminders/setup" in resp.headers["Location"]

    csrf = _extract_csrf(client.get("/reminders/setup").get_data(as_text=True))
    setup_resp = client.post(
        "/reminders/setup",
        data={
            "csrf_token": csrf,
            "enabled_water": "1",
            "interval_water": "90",
            "enabled_food": "1",
            "interval_food": "240",
        },
        follow_redirects=True,
    )
    assert setup_resp.status_code == 200
    assert "Olá, ana." in setup_resp.get_data(as_text=True)

    reminders = CareReminderRepository().list_all(user_id=user.id)
    assert len(reminders) == 2
    assert reminders[0].title == "Beber água"
    assert reminders[0].interval_minutes == 90


def test_due_reminder_returns_single_oldest_and_supports_done_and_snooze(isolated_db):
    user = UserRepository().create_user("ana", "segredo123")
    repo = CareReminderRepository()
    now = datetime(2026, 12, 9, 12, 0, 0)

    water = repo.create(
        title="Beber água",
        interval_minutes=120,
        user_id=user.id,
        last_completed_at=now - timedelta(minutes=150),
    )
    food = repo.create(
        title="Comer algo",
        interval_minutes=240,
        user_id=user.id,
        last_completed_at=now - timedelta(minutes=250),
    )

    due = repo.get_due_reminder(user_id=user.id, now=now)
    assert due is not None
    assert due.id == water.id

    repo.snooze(water.id, minutes=20, now=now, user_id=user.id)
    due2 = repo.get_due_reminder(user_id=user.id, now=now)
    assert due2 is not None
    assert due2.id == food.id

    repo.mark_done(food.id, now=now, user_id=user.id)
    assert repo.get_due_reminder(user_id=user.id, now=now) is None

    due3 = repo.get_due_reminder(user_id=user.id, now=now + timedelta(minutes=21))
    assert due3 is not None
    assert due3.id == water.id


def test_web_banner_shows_single_due_reminder_and_actions_work(isolated_db):
    user_repo = UserRepository()
    user = user_repo.create_user("ana", "segredo123")
    user_repo.mark_reminders_configured(user.id)

    repo = CareReminderRepository()
    past = datetime.now() - timedelta(hours=3)
    water = repo.create(
        title="Beber água",
        interval_minutes=60,
        user_id=user.id,
        gentle_message="Bebe um golo de água.",
        last_completed_at=past,
    )

    client = _login_client()
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Beber água" in html
    assert "Lembrar daqui a 20 min" in html

    csrf = _extract_csrf(html)
    snooze_resp = client.post(
        f"/reminders/{water.id}/snooze",
        data={"csrf_token": csrf, "next": "/"},
        follow_redirects=True,
    )
    assert snooze_resp.status_code == 200
    assert "Lembrar daqui a 20 min" not in snooze_resp.get_data(as_text=True)

    rem_csrf = _extract_csrf(client.get("/reminders").get_data(as_text=True))
    create_resp = client.post(
        "/reminders",
        data={
            "csrf_token": rem_csrf,
            "title": "Tomar medicação",
            "interval_minutes": "480",
        },
        follow_redirects=True,
    )
    assert create_resp.status_code == 200
    assert "Tomar medicação" in create_resp.get_data(as_text=True)
