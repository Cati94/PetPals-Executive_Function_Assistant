"""Testes para encriptação na BD, autenticação privada, CSRF e modos de detalhe."""

import re
import sqlite3

from cryptography.fernet import Fernet
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.core.crypto as crypto_module
import app.database.database as db_module
import app.database.session as session_module
from app.api.web import _failed_logins, app as flask_app
from app.database.models import Base, DetailMode, EnergyLevel
from app.database.repositories.checkin_repository import CheckInRepository
from app.database.repositories.project_repository import ProjectRepository
from app.database.repositories.reminder_repository import CareReminderRepository
from app.database.repositories.task_repository import TaskRepository
from app.database.repositories.user_repository import UserRepository


def _extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


@pytest.fixture()
def isolated_env(tmp_path, monkeypatch):
    """BD SQLite isolada + chave Fernet temporária + rate-limit limpo."""
    db_file = tmp_path / "test_security.db"
    test_engine = create_engine(f"sqlite:///{db_file}", echo=False)
    TestSessionLocal = sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
    )
    Base.metadata.create_all(bind=test_engine)

    monkeypatch.setenv("PETPALS_ENCRYPTION_KEY", Fernet.generate_key().decode())
    crypto_module.reset_crypto_cache()
    _failed_logins.clear()
    monkeypatch.setattr(db_module, "engine", test_engine)
    monkeypatch.setattr(session_module, "SessionLocal", TestSessionLocal)
    yield db_file
    crypto_module.reset_crypto_cache()
    _failed_logins.clear()
    test_engine.dispose()


def test_sensitive_fields_are_encrypted_at_rest_in_sqlite(isolated_env):
    user = UserRepository().create_user("catarina", "chaveSegura123")
    project = ProjectRepository().create(
        name="Projeto Secreto",
        user_id=user.id,
        description="Notas privadas do projeto",
    )
    task = TaskRepository().create(
        title="Marcar consulta médica",
        user_id=user.id,
        description="Levar exames antigos",
        project=project,
    )
    TaskRepository().save_steps(
        task.id,
        ["Procurar cartão de saúde", "Ligar para a clínica"],
        user_id=user.id,
    )
    CareReminderRepository().create(
        title="Tomar vitamina D",
        interval_minutes=720,
        user_id=user.id,
        gentle_message="Com um copo de água",
    )

    # Leitura direta em SQLite confirma que o texto em claro NÃO está no ficheiro .db
    raw_conn = sqlite3.connect(isolated_env)
    raw_title, raw_desc, raw_steps = raw_conn.execute(
        "SELECT title, description, steps FROM tasks WHERE id = ?",
        (task.id,),
    ).fetchone()
    raw_proj_name = raw_conn.execute(
        "SELECT name FROM projects WHERE id = ?",
        (project.id,),
    ).fetchone()[0]
    raw_rem_title, raw_rem_msg = raw_conn.execute(
        "SELECT title, gentle_message FROM care_reminders LIMIT 1"
    ).fetchone()
    raw_conn.close()

    for cipher in (raw_title, raw_desc, raw_steps, raw_proj_name, raw_rem_title, raw_rem_msg):
        assert cipher.startswith("enc::")

    assert "Marcar consulta médica" not in raw_title
    assert "Levar exames antigos" not in raw_desc
    assert "clínica" not in raw_steps
    assert "Projeto Secreto" not in raw_proj_name
    assert "Tomar vitamina D" not in raw_rem_title

    # Através do repositório, tudo é decifrado transparentemente
    loaded_task = TaskRepository().get_by_id(task.id, user_id=user.id)
    assert loaded_task.title == "Marcar consulta médica"
    assert loaded_task.description == "Levar exames antigos"
    assert loaded_task.steps == ["Procurar cartão de saúde", "Ligar para a clínica"]
    assert loaded_task.project.name == "Projeto Secreto"


def test_first_account_setup_locks_public_registration_and_enforces_csrf(isolated_env):
    flask_app.testing = True
    client = flask_app.test_client()

    # Sem utilizadores -> redireciona para /setup-account
    resp = client.get("/")
    assert resp.status_code == 302
    assert "/setup-account" in resp.headers["Location"]

    # POST sem CSRF token é rejeitado com 403
    bad_post = client.post(
        "/setup-account",
        data={"username": "catarina", "password": "password123", "confirm_password": "password123"},
    )
    assert bad_post.status_code == 403

    csrf = _extract_csrf(client.get("/setup-account").get_data(as_text=True))
    create_resp = client.post(
        "/setup-account",
        data={
            "csrf_token": csrf,
            "username": "catarina",
            "password": "password123",
            "confirm_password": "password123",
            "detail_mode": "calm",
        },
        follow_redirects=False,
    )
    assert create_resp.status_code == 302
    assert "/reminders/setup" in create_resp.headers["Location"]

    # Novo visitante já não pode aceder ao /setup-account (registo público bloqueado)
    other_client = flask_app.test_client()
    assert other_client.get("/setup-account").status_code == 302
    other_csrf = _extract_csrf(other_client.get("/login").get_data(as_text=True))
    blocked = other_client.post(
        "/setup-account",
        data={
            "csrf_token": other_csrf,
            "username": "intruso",
            "password": "password123",
            "confirm_password": "password123",
        },
    )
    assert blocked.status_code == 403


def test_login_rate_limit_and_user_isolation(isolated_env):
    user_repo = UserRepository()
    alice = user_repo.create_user("alice", "alice12345")
    bob = user_repo.create_user("bob", "bob123456")
    user_repo.mark_reminders_configured(alice.id)
    user_repo.mark_reminders_configured(bob.id)

    alice_task = TaskRepository().create(title="Tarefa privada da Alice", user_id=alice.id)
    TaskRepository().create(title="Tarefa privada do Bob", user_id=bob.id)

    flask_app.testing = True
    client = flask_app.test_client()
    csrf = _extract_csrf(client.get("/login").get_data(as_text=True))

    # 5 tentativas erradas disparam cooldown 429 na 6.ª tentativa
    for _ in range(5):
        r = client.post(
            "/login",
            data={"csrf_token": csrf, "username": "bob", "password": "errada"},
        )
        assert r.status_code == 401

    locked = client.post(
        "/login",
        data={"csrf_token": csrf, "username": "bob", "password": "bob123456"},
    )
    assert locked.status_code == 429

    # Alice faz login e só vê a sua tarefa; não consegue aceder aos passos da tarefa do Bob
    ok = client.post(
        "/login",
        data={"csrf_token": csrf, "username": "alice", "password": "alice12345", "remember": "1"},
        follow_redirects=True,
    )
    assert ok.status_code == 200

    tasks_html = client.get("/tasks").get_data(as_text=True)
    assert "Tarefa privada da Alice" in tasks_html
    assert "Tarefa privada do Bob" not in tasks_html
    assert TaskRepository().get_by_id(alice_task.id, user_id=bob.id) is None


def test_detail_modes_calm_vs_full_and_compact_checkin(isolated_env):
    user_repo = UserRepository()
    user = user_repo.create_user("ana", "segredo123", detail_mode=DetailMode.CALM.value)
    user_repo.mark_reminders_configured(user.id)

    project = ProjectRepository().create(name="Faculdade", user_id=user.id)
    TaskRepository().create(
        title="Rever resumo",
        user_id=user.id,
        description="Descrição detalhada opcional",
        energy_level=EnergyLevel.LOW,
        estimated_minutes=15,
        project=project,
    )
    CheckInRepository().create(energy=2, mood=2, focus=2, user_id=user.id)

    flask_app.testing = True
    client = flask_app.test_client()
    csrf = _extract_csrf(client.get("/login").get_data(as_text=True))
    resp = client.post(
        "/login",
        data={"csrf_token": csrf, "username": "ana", "password": "segredo123"},
        follow_redirects=True,
    )
    calm_html = resp.get_data(as_text=True)

    # Modo Calmo: check-in compacto + tarefa/passo, mas sem contadores nem projetos nem descrição
    assert "Estado de hoje:" in calm_html
    assert "Rever resumo" in calm_html
    assert "Tarefas por concluir" not in calm_html
    assert "Descrição detalhada opcional" not in calm_html
    assert "Projetos ativos" not in calm_html

    # Alterna para Modo Completo pela barra superior
    toggle_csrf = _extract_csrf(calm_html)
    full_resp = client.post(
        "/preferences/detail-mode",
        data={"csrf_token": toggle_csrf, "detail_mode": "full", "next": "/"},
        follow_redirects=True,
    )
    full_html = full_resp.get_data(as_text=True)
    assert "Tarefas por concluir" in full_html
    assert "Descrição detalhada opcional" in full_html
    assert "Projetos ativos" in full_html
    assert "Faculdade" in full_html
