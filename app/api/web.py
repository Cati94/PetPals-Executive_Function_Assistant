"""Interface web local/remota do PetPals com login privado, CSRF e encriptação."""

from collections import defaultdict
from datetime import datetime, timedelta
import os
from pathlib import Path
import secrets
import time

from flask import (
    Flask,
    abort,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from werkzeug.middleware.proxy_fix import ProxyFix

from app.core.config import settings
from app.core.crypto import get_or_create_secret_key
from app.core.startup import startup
from app.database.database import initialize_database
from app.database.models import (
    DetailMode,
    EnergyLevel,
    Priority,
    TaskStatus,
)
from app.database.repositories.checkin_repository import CheckInRepository
from app.database.repositories.project_repository import ProjectRepository
from app.database.repositories.reminder_repository import CareReminderRepository
from app.database.repositories.task_repository import TaskRepository
from app.database.repositories.user_repository import UserRepository
from app.decomposer.decomposer import TaskDecomposer
from app.services.recommendation_service import RecommendationService
from app.user.user_state import Energy, Focus, Mood, UserState


app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.secret_key = get_or_create_secret_key()
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=settings.PETPALS_COOKIE_SECURE,
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
)

user_repository = UserRepository()
task_repository = TaskRepository()
project_repository = ProjectRepository()
checkin_repository = CheckInRepository()
reminder_repository = CareReminderRepository()
decomposer = TaskDecomposer()
recommendation_service = RecommendationService()

_db_ready = False
_failed_logins: dict[str, list[float]] = defaultdict(list)

PUBLIC_ENDPOINTS = {
    "static",
    "service_worker",
    "health",
    "login",
    "setup_account",
}

DEFAULT_REMINDER_PRESETS = [
    {
        "key": "water",
        "title": "Beber água",
        "interval_minutes": 120,
        "gentle_message": "Um copo de água ajuda o corpo e a mente a manter o equilíbrio.",
    },
    {
        "key": "food",
        "title": "Comer alguma coisa",
        "interval_minutes": 240,
        "gentle_message": "Mesmo um lanche pequeno já faz diferença na tua energia.",
    },
    {
        "key": "break",
        "title": "Fazer uma pausa curta",
        "interval_minutes": 90,
        "gentle_message": "Estica os ombros, olha para longe do ecrã e respira fundo.",
    },
]

ENERGY_LABELS = {
    1: "Muito baixa",
    2: "Baixa",
    3: "Normal",
    4: "Alta",
    5: "Muito alta",
}

MOOD_LABELS = {
    1: "Muito mau",
    2: "Mau",
    3: "Normal",
    4: "Bom",
    5: "Muito bom",
}

FOCUS_LABELS = {
    1: "Muito baixo",
    2: "Baixo",
    3: "Normal",
    4: "Alto",
    5: "Muito alto",
}


def _get_csrf_token() -> str:
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


@app.context_processor
def _inject_template_globals():
    current_user = getattr(g, "current_user", None)
    detail_mode = (
        current_user.detail_mode
        if current_user is not None
        else DetailMode.FULL.value
    )
    return {
        "csrf_token": _get_csrf_token(),
        "current_user": current_user,
        "detail_mode": detail_mode,
        "energy_labels": ENERGY_LABELS,
        "mood_labels": MOOD_LABELS,
        "focus_labels": FOCUS_LABELS,
    }


@app.before_request
def _security_and_auth_guard():
    """Garante BD pronta, proteção CSRF e autenticação em rotas privadas."""
    global _db_ready
    if not _db_ready and not app.testing:
        initialize_database()
        _db_ready = True

    if request.method == "POST":
        expected = session.get("csrf_token", "")
        provided = (
            request.form.get("csrf_token")
            or request.headers.get("X-CSRF-Token")
            or ""
        )
        if not expected or not secrets.compare_digest(expected, provided):
            abort(403, description="Pedido inválido ou expirado (CSRF).")

    g.current_user = None
    user_id = session.get("user_id")
    if isinstance(user_id, int):
        g.current_user = user_repository.get_by_id(user_id)
        if g.current_user is None:
            session.pop("user_id", None)

    endpoint = request.endpoint or ""
    if endpoint in PUBLIC_ENDPOINTS:
        return None

    if user_repository.count_users() == 0:
        return redirect(url_for("setup_account"))

    if g.current_user is None:
        return redirect(url_for("login"))

    return None


@app.get("/health")
def health():
    return jsonify({"status": "ok"})


@app.get("/service-worker.js")
def service_worker():
    return send_from_directory(
        app.static_folder,
        "service-worker.js",
        mimetype="application/javascript",
    )


def _client_rate_key(username: str) -> str:
    ip = request.remote_addr or "local"
    return f"{ip}:{username.strip().lower()}"


def _is_rate_limited(key: str) -> bool:
    now = time.monotonic()
    window = [ts for ts in _failed_logins[key] if now - ts < 300]
    _failed_logins[key] = window
    return len(window) >= 5 and (now - window[-1]) < 60


def _record_login_failure(key: str) -> None:
    _failed_logins[key].append(time.monotonic())


def _clear_login_failures(key: str) -> None:
    _failed_logins.pop(key, None)


def _clear_transient_session_state() -> None:
    for key in (
        "daily_state",
        "assessment_dismissed",
        "skipped_task_ids",
        "effective_energy_cap",
        "transition",
        "resting_mode",
    ):
        session.pop(key, None)


@app.route("/setup-account", methods=["GET", "POST"])
def setup_account():
    """Cria a primeira conta privada (bloqueado assim que existir 1 conta)."""
    if user_repository.count_users() > 0:
        if request.method == "POST":
            abort(403, description="Registo público desativado.")
        return redirect(url_for("login"))

    if request.method == "GET":
        return render_template("setup_account.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    confirm_password = request.form.get("confirm_password", "")
    detail_mode = request.form.get("detail_mode", DetailMode.FULL.value)

    if not username or len(username) > 80:
        return (
            render_template(
                "setup_account.html",
                error="Escolhe um nome de utilizador válido.",
                username=username,
            ),
            400,
        )

    if len(password) < 8:
        return (
            render_template(
                "setup_account.html",
                error="A palavra-passe deve ter pelo menos 8 caracteres.",
                username=username,
            ),
            400,
        )

    if password != confirm_password:
        return (
            render_template(
                "setup_account.html",
                error="As palavras-passe não coincidem.",
                username=username,
            ),
            400,
        )

    user = user_repository.create_user(
        username=username,
        password=password,
        detail_mode=detail_mode,
    )
    _clear_transient_session_state()
    session["user_id"] = user.id
    session.permanent = True
    return redirect(url_for("reminders_setup"))


@app.route("/login", methods=["GET", "POST"])
def login():
    """Autenticação privada com sessão persistente opcional (30 dias)."""
    if user_repository.count_users() == 0:
        return redirect(url_for("setup_account"))

    if g.current_user is not None:
        return redirect(url_for("dashboard"))

    if request.method == "GET":
        return render_template("login.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    remember = request.form.get("remember") == "1"

    rate_key = _client_rate_key(username)
    if _is_rate_limited(rate_key):
        return (
            render_template(
                "login.html",
                error="Muitas tentativas seguidas. Aguarda um minuto antes de tentar novamente.",
                username=username,
            ),
            429,
        )

    user = user_repository.verify_credentials(username, password)
    if user is None:
        _record_login_failure(rate_key)
        return (
            render_template(
                "login.html",
                error="Nome de utilizador ou palavra-passe inválidos.",
                username=username,
            ),
            401,
        )

    _clear_login_failures(rate_key)
    csrf = _get_csrf_token()
    session.clear()
    session["csrf_token"] = csrf
    session["user_id"] = user.id
    session.permanent = remember
    return redirect(url_for("dashboard"))


@app.post("/logout")
def logout():
    """Termina a sessão atual de forma segura."""
    session.clear()
    return redirect(url_for("login"))


@app.post("/preferences/detail-mode")
def update_detail_mode():
    """Alterna entre modo Calmo e modo Completo em qualquer página."""
    mode = request.form.get("detail_mode", DetailMode.FULL.value)
    user_repository.update_detail_mode(g.current_user.id, mode)
    return redirect(_safe_next_url("dashboard"))


@app.route("/account", methods=["GET", "POST"])
def account_page():
    """Preferências de detalhe, alteração de palavra-passe e sessão."""
    if request.method == "GET":
        return render_template("account.html")

    action = request.form.get("action", "preferences")
    if action == "password":
        current_pw = request.form.get("current_password", "")
        new_pw = request.form.get("new_password", "")
        confirm_pw = request.form.get("confirm_password", "")

        verified = user_repository.verify_credentials(
            g.current_user.username,
            current_pw,
        )
        if verified is None:
            return (
                render_template(
                    "account.html",
                    error="A palavra-passe atual não está correta.",
                ),
                400,
            )
        if len(new_pw) < 8:
            return (
                render_template(
                    "account.html",
                    error="A nova palavra-passe deve ter pelo menos 8 caracteres.",
                ),
                400,
            )
        if new_pw != confirm_pw:
            return (
                render_template(
                    "account.html",
                    error="As novas palavras-passe não coincidem.",
                ),
                400,
            )

        user_repository.update_password(g.current_user.id, new_pw)
        return render_template(
            "account.html",
            notice="Palavra-passe atualizada com sucesso.",
        )

    mode = request.form.get("detail_mode", DetailMode.FULL.value)
    updated = user_repository.update_detail_mode(g.current_user.id, mode)
    if updated is not None:
        g.current_user = updated
    return render_template(
        "account.html",
        notice="Preferência de detalhe guardada.",
    )


def _get_user_state(user_id: int) -> tuple[UserState | None, bool]:
    """Recupera a avaliação da sessão ou o último check-in de hoje na BD."""
    values = session.get("daily_state")
    if values:
        try:
            return (
                UserState(
                    energy=Energy(values["energy"]),
                    mood=Mood(values["mood"]),
                    focus=Focus(values["focus"]),
                ),
                False,
            )
        except (KeyError, TypeError, ValueError):
            session.pop("daily_state", None)

    if session.get("assessment_dismissed"):
        return None, False

    latest = checkin_repository.get_latest_today(user_id=user_id)
    if latest is None:
        return None, False

    try:
        return (
            UserState(
                energy=Energy(latest.energy),
                mood=Mood(latest.mood),
                focus=Focus(latest.focus),
            ),
            True,
        )
    except ValueError:
        return None, False


def _recommend_task(state: UserState, user_id: int):
    """Escolhe uma tarefa compatível usando energia, humor e foco."""
    tasks = task_repository.get_pending_tasks(user_id=user_id)
    if not tasks:
        return None

    skipped_ids = set(session.get("skipped_task_ids") or [])
    effective_state = state
    energy_cap = session.get("effective_energy_cap")
    if isinstance(energy_cap, int) and state.energy.value > energy_cap:
        effective_state = UserState(
            energy=Energy(energy_cap),
            mood=state.mood,
            focus=state.focus,
        )

    return recommendation_service.recommend(
        tasks,
        effective_state,
        excluded_task_ids=skipped_ids,
    )


def _needs_reminder_setup() -> bool:
    """Indica se ainda é necessário mostrar a configuração inicial de lembretes."""
    user = g.current_user
    if user.reminders_configured:
        return False
    return len(reminder_repository.list_all(user_id=user.id)) == 0


def _safe_next_url(default_endpoint: str = "dashboard") -> str:
    """Valida redirecionamento local após ações de formulários."""
    target = (request.form.get("next") or "").strip()
    if target.startswith("/") and not target.startswith("//"):
        return target
    return url_for(default_endpoint)


def _format_reminder_status(reminder, now: datetime) -> str:
    """Devolve o estado legível de um recordatório sem linguagem punitiva."""
    if not reminder.active:
        return "Pausado"

    due_at = reminder_repository.next_due_at(reminder)
    if now >= due_at:
        return "Pronto para lembrar"

    remaining_minutes = max(1, int((due_at - now).total_seconds() // 60) + 1)
    if remaining_minutes >= 60:
        hours = remaining_minutes // 60
        mins = remaining_minutes % 60
        return f"Daqui a {hours}h {mins:02d}m" if mins else f"Daqui a {hours}h"
    return f"Daqui a {remaining_minutes} min"


@app.get("/")
def dashboard():
    if _needs_reminder_setup():
        return redirect(url_for("reminders_setup"))

    user_id = g.current_user.id
    all_tasks = task_repository.list_all(user_id=user_id)
    all_projects = project_repository.list_all(user_id=user_id)

    pending_tasks = [
        task for task in all_tasks
        if task.status != TaskStatus.DONE
    ]
    completed_count = sum(
        task.status == TaskStatus.DONE
        for task in all_tasks
    )

    state, checkin_from_today = _get_user_state(user_id=user_id)
    transition = session.get("transition")
    resting_mode = bool(session.get("resting_mode"))
    recommendation = None
    context = None
    recommendation_reason = None
    recommendation_soft_note = None
    due_reminder = reminder_repository.get_due_reminder(user_id=user_id)

    if state and not transition and not resting_mode:
        result = _recommend_task(state, user_id=user_id)
        if result:
            recommendation = result.task
            context = result.context
            recommendation_reason = result.reason
            recommendation_soft_note = result.soft_note

            if not recommendation.steps:
                steps = decomposer.decompose(recommendation)
                recommendation = task_repository.save_steps(
                    recommendation.id,
                    steps,
                    user_id=user_id,
                )

    return render_template(
        "index.html",
        tasks=pending_tasks,
        projects=[
            project for project in all_projects if project.active
        ],
        completed_count=completed_count,
        priorities=list(Priority),
        energy_levels=list(EnergyLevel),
        state=state,
        checkin_from_today=checkin_from_today,
        transition=transition,
        resting_mode=resting_mode,
        recommendation=recommendation,
        decision_context=context,
        recommendation_reason=recommendation_reason,
        recommendation_soft_note=recommendation_soft_note,
        due_reminder=due_reminder,
    )


@app.post("/assessment")
def assessment():
    """Guarda energia, humor e foco na BD e na sessão para a recomendação."""
    try:
        energy = Energy(int(request.form["energy"]))
        mood = Mood(int(request.form["mood"]))
        focus = Focus(int(request.form["focus"]))
    except (KeyError, TypeError, ValueError):
        return redirect(url_for("dashboard"))

    checkin_repository.create(
        energy=energy.value,
        mood=mood.value,
        focus=focus.value,
        user_id=g.current_user.id,
    )
    session.pop("assessment_dismissed", None)
    session.pop("skipped_task_ids", None)
    session.pop("effective_energy_cap", None)
    session.pop("transition", None)
    session.pop("resting_mode", None)
    session["daily_state"] = {
        "energy": energy.value,
        "mood": mood.value,
        "focus": focus.value,
    }

    return redirect(url_for("dashboard"))


@app.get("/tasks")
def tasks_page():
    all_tasks = task_repository.list_all(user_id=g.current_user.id)
    pending_tasks = [
        task for task in all_tasks
        if task.status != TaskStatus.DONE
    ]
    completed_tasks = [
        task for task in all_tasks
        if task.status == TaskStatus.DONE
    ]

    return render_template(
        "tasks.html",
        tasks=pending_tasks,
        completed_tasks=completed_tasks,
    )


@app.route("/tasks/new", methods=["GET", "POST"])
def new_task():
    user_id = g.current_user.id
    projects = [
        project for project in project_repository.list_all(user_id=user_id)
        if project.active
    ]

    if request.method == "GET":
        return render_template(
            "task_new.html",
            projects=projects,
            priorities=list(Priority),
            energy_levels=list(EnergyLevel),
        )

    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    context = request.form.get("context", "general").strip() or "general"

    if not title:
        return (
            render_template(
                "task_new.html",
                projects=projects,
                priorities=list(Priority),
                energy_levels=list(EnergyLevel),
                error="Introduz um título para a tarefa.",
            ),
            400,
        )

    try:
        priority = Priority(request.form.get("priority", "medium"))
        energy_level = EnergyLevel(
            request.form.get("energy_level", "medium")
        )
        estimated_minutes = int(
            request.form.get("estimated_minutes", "30")
        )

        if not 1 <= estimated_minutes <= 1440:
            raise ValueError

        project_id_raw = request.form.get("project_id", "").strip()
        project = None

        if project_id_raw:
            project_id = int(project_id_raw)
            project = next(
                (
                    item for item in projects
                    if item.id == project_id
                ),
                None,
            )
            if project is None:
                raise ValueError

    except (ValueError, TypeError):
        return (
            render_template(
                "task_new.html",
                projects=projects,
                priorities=list(Priority),
                energy_levels=list(EnergyLevel),
                error="Verifica a prioridade, energia, duração e projeto.",
            ),
            400,
        )

    task_repository.create(
        title=title,
        user_id=user_id,
        description=description,
        priority=priority,
        energy_level=energy_level,
        estimated_minutes=estimated_minutes,
        context=context,
        project=project,
    )

    return redirect(url_for("tasks_page"))


@app.post("/tasks/<int:task_id>/continue")
def continue_task(task_id):
    user_id = g.current_user.id
    task = task_repository.get_by_id(task_id, user_id=user_id)

    if task is None or task.status == TaskStatus.DONE:
        return redirect(url_for("dashboard"))

    if not task.steps:
        task_repository.save_steps(
            task_id,
            decomposer.decompose(task),
            user_id=user_id,
        )

    updated = task_repository.advance_step(task_id, user_id=user_id)
    if updated and updated.status == TaskStatus.DONE:
        session["transition"] = {
            "task_title": updated.title,
            "completed_steps": len(updated.steps),
        }
    return redirect(url_for("dashboard"))


@app.post("/tasks/<int:task_id>/complete")
def complete_task(task_id):
    user_id = g.current_user.id
    completed = task_repository.complete(task_id, user_id=user_id)
    if completed and request.form.get("from_dashboard") == "1":
        session["transition"] = {
            "task_title": completed.title,
            "completed_steps": len(completed.steps),
        }
        return redirect(url_for("dashboard"))
    if request.form.get("from_tasks") == "1":
        return redirect(url_for("tasks_page"))
    return redirect(url_for("dashboard"))


@app.post("/tasks/<int:task_id>/skip")
def skip_task(task_id: int):
    """Permite trocar de tarefa sem culpa com motivo opcional."""
    user_id = g.current_user.id
    if task_repository.get_by_id(task_id, user_id=user_id) is None:
        return redirect(url_for("dashboard"))

    reason = request.form.get("reason", "not_now")
    if reason == "big_step":
        return redirect(url_for("task_steps_page", task_id=task_id, hint="split"))

    skipped = list(session.get("skipped_task_ids") or [])
    if task_id not in skipped:
        skipped.append(task_id)
    session["skipped_task_ids"] = skipped

    if reason == "low_energy":
        session["effective_energy_cap"] = 2

    return redirect(url_for("dashboard"))


@app.post("/transition/next")
def transition_next():
    """Avança da transição suave para a próxima sugestão."""
    session.pop("transition", None)
    session.pop("resting_mode", None)
    return redirect(url_for("dashboard"))


@app.post("/transition/stop")
def transition_stop():
    """Coloca a interface em modo de pausa tranquila."""
    session.pop("transition", None)
    session["resting_mode"] = True
    return redirect(url_for("dashboard"))


@app.post("/transition/resume")
def transition_resume():
    """Sai do modo de pausa quando o utilizador estiver pronto."""
    session.pop("resting_mode", None)
    return redirect(url_for("dashboard"))


@app.route("/tasks/<int:task_id>/steps", methods=["GET", "POST"])
def task_steps_page(task_id: int):
    """Página dedicada para editar e ajustar passos de uma tarefa."""
    user_id = g.current_user.id
    task = task_repository.get_by_id(task_id, user_id=user_id)
    if task is None:
        return redirect(url_for("tasks_page"))

    if request.method == "GET":
        steps = task.steps or decomposer.decompose_local(task)
        notice = None
        if request.args.get("hint") == "split":
            notice = (
                "Podes dividir o passo atual em partes ainda mais pequenas "
                "ou pedir uma nova sugestão abaixo."
            )
        elif request.args.get("notice") == "ollama_ok":
            notice = "Passos sugeridos pelo Ollama local e guardados."
        elif request.args.get("notice") == "ollama_fallback":
            notice = (
                "O Ollama local não respondeu — gerámos sugestões com os "
                "templates locais para poderes ajustar."
            )
        elif request.args.get("notice") == "local_ok":
            notice = "Sugestões atualizadas a partir dos templates locais."

        return render_template(
            "task_steps.html",
            task=task,
            steps_text="\n".join(steps),
            notice=notice,
        )

    raw_steps = request.form.get("steps_text", "")
    parsed_steps = decomposer.parse_steps_text(raw_steps)
    if not parsed_steps:
        return (
            render_template(
                "task_steps.html",
                task=task,
                steps_text=raw_steps,
                error="Introduz pelo menos um passo pequeno.",
            ),
            400,
        )

    task_repository.save_steps(
        task_id,
        parsed_steps,
        reset_progress=False,
        user_id=user_id,
    )
    return redirect(url_for("tasks_page"))


@app.post("/tasks/<int:task_id>/steps/regenerate")
def regenerate_task_steps(task_id: int):
    """Gera passos por templates locais ou Ollama local opcional."""
    user_id = g.current_user.id
    task = task_repository.get_by_id(task_id, user_id=user_id)
    if task is None:
        return redirect(url_for("tasks_page"))

    mode = request.form.get("mode", "local")
    if mode == "ollama":
        ai_steps = decomposer.decompose_with_ollama(task)
        if ai_steps:
            task_repository.save_steps(
                task_id,
                ai_steps,
                reset_progress=False,
                user_id=user_id,
            )
            return redirect(
                url_for("task_steps_page", task_id=task_id, notice="ollama_ok")
            )
        local_steps = decomposer.decompose_local(task)
        task_repository.save_steps(
            task_id,
            local_steps,
            reset_progress=False,
            user_id=user_id,
        )
        return redirect(
            url_for("task_steps_page", task_id=task_id, notice="ollama_fallback")
        )

    local_steps = decomposer.decompose_local(task)
    task_repository.save_steps(
        task_id,
        local_steps,
        reset_progress=False,
        user_id=user_id,
    )
    return redirect(url_for("task_steps_page", task_id=task_id, notice="local_ok"))


@app.post("/assessment/reset")
def reset_assessment():
    session.pop("daily_state", None)
    session["assessment_dismissed"] = True
    return redirect(url_for("dashboard"))


@app.route("/reminders/setup", methods=["GET", "POST"])
def reminders_setup():
    """Configuração inicial dos intervalos de autocuidado."""
    user_id = g.current_user.id
    if request.method == "GET":
        return render_template(
            "reminders_setup.html",
            defaults=DEFAULT_REMINDER_PRESETS,
        )

    if request.form.get("skip") == "1":
        user_repository.mark_reminders_configured(user_id)
        return redirect(url_for("dashboard"))

    for preset in DEFAULT_REMINDER_PRESETS:
        key = preset["key"]
        if request.form.get(f"enabled_{key}") != "1":
            continue

        try:
            interval = int(
                request.form.get(f"interval_{key}", preset["interval_minutes"])
            )
        except (TypeError, ValueError):
            interval = preset["interval_minutes"]

        interval = max(15, min(1440, interval))
        reminder_repository.create(
            title=preset["title"],
            interval_minutes=interval,
            user_id=user_id,
            gentle_message=preset["gentle_message"],
            active=True,
        )

    user_repository.mark_reminders_configured(user_id)
    return redirect(url_for("dashboard"))


def _render_reminders_page(error: str | None = None, status_code: int = 200):
    now = datetime.now()
    reminders = reminder_repository.list_all(user_id=g.current_user.id)
    items = [
        {
            "reminder": reminder,
            "status_label": _format_reminder_status(reminder, now),
        }
        for reminder in reminders
    ]
    return (
        render_template(
            "reminders.html",
            reminder_items=items,
            error=error,
        ),
        status_code,
    )


@app.get("/reminders")
def reminders_page():
    """Lista e permite gerir recordatórios de autocuidado."""
    return _render_reminders_page()


@app.post("/reminders")
def create_reminder():
    """Cria um novo recordatório de autocuidado."""
    title = request.form.get("title", "").strip()
    gentle_message = request.form.get("gentle_message", "").strip()
    if not title:
        return _render_reminders_page(
            error="Introduz um nome para o lembrete.",
            status_code=400,
        )

    try:
        interval_minutes = int(request.form.get("interval_minutes", "120"))
        if not 15 <= interval_minutes <= 1440:
            raise ValueError
    except (TypeError, ValueError):
        return _render_reminders_page(
            error="O intervalo deve estar entre 15 e 1440 minutos.",
            status_code=400,
        )

    user_id = g.current_user.id
    reminder_repository.create(
        title=title,
        interval_minutes=interval_minutes,
        user_id=user_id,
        gentle_message=gentle_message,
        active=True,
    )
    user_repository.mark_reminders_configured(user_id)
    return redirect(url_for("reminders_page"))


@app.post("/reminders/<int:reminder_id>/done")
def complete_reminder(reminder_id: int):
    """Marca um recordatório como feito agora e reinicia o intervalo."""
    reminder_repository.mark_done(reminder_id, user_id=g.current_user.id)
    return redirect(_safe_next_url("dashboard"))


@app.post("/reminders/<int:reminder_id>/snooze")
def snooze_reminder(reminder_id: int):
    """Adia o recordatório por 20 minutos."""
    reminder_repository.snooze(
        reminder_id,
        minutes=20,
        user_id=g.current_user.id,
    )
    return redirect(_safe_next_url("dashboard"))


@app.post("/reminders/<int:reminder_id>/toggle")
def toggle_reminder(reminder_id: int):
    """Pausa ou retoma um recordatório."""
    reminder_repository.toggle_active(reminder_id, user_id=g.current_user.id)
    return redirect(url_for("reminders_page"))


@app.post("/reminders/<int:reminder_id>/update")
def update_reminder(reminder_id: int):
    """Atualiza intervalo, título e mensagem de um recordatório."""
    title = request.form.get("title", "").strip()
    gentle_message = request.form.get("gentle_message", "").strip()
    if not title:
        return _render_reminders_page(
            error="O título do lembrete não pode ficar vazio.",
            status_code=400,
        )

    try:
        interval_minutes = int(request.form.get("interval_minutes", "120"))
        if not 15 <= interval_minutes <= 1440:
            raise ValueError
    except (TypeError, ValueError):
        return _render_reminders_page(
            error="O intervalo deve estar entre 15 e 1440 minutos.",
            status_code=400,
        )

    reminder_repository.update(
        reminder_id,
        title=title,
        interval_minutes=interval_minutes,
        gentle_message=gentle_message,
        user_id=g.current_user.id,
    )
    return redirect(url_for("reminders_page"))


@app.post("/reminders/<int:reminder_id>/delete")
def delete_reminder(reminder_id: int):
    """Remove um recordatório."""
    reminder_repository.delete(reminder_id, user_id=g.current_user.id)
    return redirect(url_for("reminders_page"))


if __name__ == "__main__":
    startup()
    cert_file = Path("certs/petpals.pem")
    key_file = Path("certs/petpals-key.pem")
    ssl_ctx = (
        (str(cert_file), str(key_file))
        if cert_file.exists() and key_file.exists()
        else None
    )
    host = os.environ.get("PETPALS_HOST", "0.0.0.0")
    port = int(os.environ.get("PETPALS_PORT", "5000"))
    app.run(
        host=host,
        port=port,
        debug=False,
        ssl_context=ssl_ctx,
    )
