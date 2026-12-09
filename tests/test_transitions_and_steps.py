"""Testes para transições suaves, troca com motivo e edição/Ollama de passos."""

import re
from types import SimpleNamespace

from cryptography.fernet import Fernet
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.core.crypto as crypto_module
import app.database.database as db_module
import app.database.session as session_module
from app.api.web import app as flask_app
from app.database.models import Base, EnergyLevel, Priority, TaskStatus
from app.database.repositories.checkin_repository import CheckInRepository
from app.database.repositories.task_repository import TaskRepository
from app.database.repositories.user_repository import UserRepository
from app.decomposer.decomposer import TaskDecomposer


def _extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


@pytest.fixture()
def isolated_db(tmp_path, monkeypatch):
    """Configura uma base de dados SQLite isolada para testes."""
    db_file = tmp_path / "test_transitions.db"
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


def _create_logged_client(username: str = "ana", password: str = "segredo123"):
    user_repo = UserRepository()
    user = user_repo.create_user(username, password)
    user_repo.mark_reminders_configured(user.id)

    flask_app.testing = True
    client = flask_app.test_client()
    csrf = _extract_csrf(client.get("/login").get_data(as_text=True))
    client.post(
        "/login",
        data={"csrf_token": csrf, "username": username, "password": password},
        follow_redirects=True,
    )
    return user, client


def test_completing_last_step_shows_transition_and_resting_flow(isolated_db):
    user, client = _create_logged_client()
    task_repo = TaskRepository()
    t1 = task_repo.create(
        title="Arrumar secretária",
        user_id=user.id,
        energy_level=EnergyLevel.LOW,
        estimated_minutes=10,
        context="personal",
    )
    task_repo.save_steps(t1.id, ["Passo único"], user_id=user.id)
    task_repo.create(
        title="Ler 5 páginas",
        user_id=user.id,
        energy_level=EnergyLevel.LOW,
        estimated_minutes=15,
        context="study",
    )

    CheckInRepository().create(energy=3, mood=3, focus=3, user_id=user.id)

    csrf = _extract_csrf(client.get("/").get_data(as_text=True))
    resp = client.post(
        f"/tasks/{t1.id}/continue",
        data={"csrf_token": csrf},
        follow_redirects=True,
    )
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "TRANSIÇÃO SUAVE" in html
    assert "Concluíste: Arrumar secretária" in html
    assert "Descansar 3 min" in html
    assert "Passar à próxima tarefa" in html
    assert "Parar por agora" in html

    stop_csrf = _extract_csrf(html)
    stop_resp = client.post(
        "/transition/stop",
        data={"csrf_token": stop_csrf},
        follow_redirects=True,
    )
    stop_html = stop_resp.get_data(as_text=True)
    assert "Estás em pausa." in stop_html
    assert "Estou pronta para voltar" in stop_html

    resume_csrf = _extract_csrf(stop_html)
    resume_resp = client.post(
        "/transition/resume",
        data={"csrf_token": resume_csrf},
        follow_redirects=True,
    )
    assert "Ler 5 páginas" in resume_resp.get_data(as_text=True)


def test_skip_task_handles_low_energy_big_step_and_not_now(isolated_db):
    user, client = _create_logged_client()
    task_repo = TaskRepository()
    heavy = task_repo.create(
        title="Configurar servidor",
        user_id=user.id,
        priority=Priority.HIGH,
        energy_level=EnergyLevel.HIGH,
        estimated_minutes=45,
        context="programming",
    )
    task_repo.create(
        title="Beber chá calmamente",
        user_id=user.id,
        priority=Priority.LOW,
        energy_level=EnergyLevel.LOW,
        estimated_minutes=10,
        context="health",
    )

    CheckInRepository().create(energy=4, mood=4, focus=4, user_id=user.id)

    first_html = client.get("/").get_data(as_text=True)
    assert "Configurar servidor" in first_html
    csrf = _extract_csrf(first_html)

    big_step_resp = client.post(
        f"/tasks/{heavy.id}/skip",
        data={"csrf_token": csrf, "reason": "big_step"},
    )
    assert big_step_resp.status_code == 302
    assert f"/tasks/{heavy.id}/steps" in big_step_resp.headers["Location"]

    low_resp = client.post(
        f"/tasks/{heavy.id}/skip",
        data={"csrf_token": csrf, "reason": "low_energy"},
        follow_redirects=True,
    )
    assert "Beber chá calmamente" in low_resp.get_data(as_text=True)


def test_edit_steps_and_ollama_fallback_on_dedicated_page(isolated_db, monkeypatch):
    user, client = _create_logged_client()
    task_repo = TaskRepository()
    task = task_repo.create(
        title="Limpar secretária",
        user_id=user.id,
        energy_level=EnergyLevel.LOW,
        estimated_minutes=15,
        context="personal",
    )
    task_repo.save_steps(task.id, ["Passo antigo 1", "Passo antigo 2"], user_id=user.id)
    task_repo.advance_step(task.id, user_id=user.id)

    csrf = _extract_csrf(client.get(f"/tasks/{task.id}/steps").get_data(as_text=True))
    save_resp = client.post(
        f"/tasks/{task.id}/steps",
        data={
            "csrf_token": csrf,
            "steps_text": "1. Pegar no pano\n2. Limpar pó\n3. Guardar pano",
        },
        follow_redirects=True,
    )
    assert save_resp.status_code == 200
    updated = task_repo.get_by_id(task.id, user_id=user.id)
    assert updated.steps == ["Pegar no pano", "Limpar pó", "Guardar pano"]
    assert updated.current_step == 1
    assert updated.status == TaskStatus.IN_PROGRESS

    def fake_post(*args, **kwargs):
        raise ConnectionError("Ollama offline")

    monkeypatch.setattr("app.decomposer.decomposer.requests.post", fake_post)
    fallback_resp = client.post(
        f"/tasks/{task.id}/steps/regenerate",
        data={"csrf_token": csrf, "mode": "ollama"},
        follow_redirects=True,
    )
    assert "O Ollama local não respondeu" in fallback_resp.get_data(as_text=True)

    def fake_post_ok(*args, **kwargs):
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"response": "1. Abrir janela\n2. Arrumar canetas\n3. Passar pano"},
        )

    monkeypatch.setattr("app.decomposer.decomposer.requests.post", fake_post_ok)
    ok_resp = client.post(
        f"/tasks/{task.id}/steps/regenerate",
        data={"csrf_token": csrf, "mode": "ollama"},
        follow_redirects=True,
    )
    assert "Passos sugeridos pelo Ollama local" in ok_resp.get_data(as_text=True)
    refreshed = task_repo.get_by_id(task.id, user_id=user.id)
    assert refreshed.steps == ["Abrir janela", "Arrumar canetas", "Passar pano"]


def test_decomposer_uses_context_templates():
    decomposer = TaskDecomposer()
    health_task = SimpleNamespace(title="Alongar costas", context="health", description="")
    steps = decomposer.decompose_local(health_task)
    assert len(steps) >= 3
    assert "2 minutos" in " ".join(steps)
