"""Serviço de recomendação adaptativa por energia, humor e foco."""

from dataclasses import dataclass

from app.database.models import EnergyLevel, Priority, Task, TaskStatus
from app.executive.decision_engine import DecisionEngine
from app.executive.executive_context import ExecutiveContext
from app.user.user_state import UserState

GENTLE_CONTEXTS = {"health", "personal", "general"}
PRIORITY_RANK = {
    Priority.HIGH: 0,
    Priority.MEDIUM: 1,
    Priority.LOW: 2,
}


@dataclass(slots=True)
class RecommendationResult:
    """Resultado de uma recomendação de tarefa adaptada ao estado atual."""

    task: Task
    context: ExecutiveContext
    reason: str
    soft_note: str | None = None


class RecommendationService:
    """Seleciona a melhor tarefa pendente segundo energia, humor e foco."""

    def __init__(self, decision_engine: DecisionEngine | None = None) -> None:
        self.decision_engine = decision_engine or DecisionEngine()

    def recommend(
        self,
        tasks: list[Task],
        state: UserState,
        excluded_task_ids: set[int] | None = None,
    ) -> RecommendationResult | None:
        """Escolhe uma única tarefa adequada ao estado atual do utilizador."""
        pending = [t for t in tasks if t.status != TaskStatus.DONE]
        if not pending:
            return None

        excluded = excluded_task_ids or set()
        candidates = [t for t in pending if t.id not in excluded]
        # Se todas as tarefas foram saltadas na sessão, volta a permitir a lista.
        if not candidates:
            candidates = pending

        context = self.decision_engine.evaluate(state)
        best_task = min(candidates, key=lambda task: self._score_task(task, state))

        reason = self._explain_choice(best_task, state, context)
        soft_note = (
            "Sugestão: faz pequenas pausas entre passos sempre que precisares."
            if context.breaks
            else None
        )

        context.recommended_task = best_task
        context.reason = reason

        return RecommendationResult(
            task=best_task,
            context=context,
            reason=reason,
            soft_note=soft_note,
        )

    @staticmethod
    def _matches_energy(task: Task, state: UserState) -> bool:
        required = task.energy_level
        if state.energy.value <= 2:
            return required == EnergyLevel.LOW
        if state.energy.value == 3:
            return required in (EnergyLevel.LOW, EnergyLevel.MEDIUM)
        return True

    def _score_task(self, task: Task, state: UserState) -> tuple:
        energy_mismatch = 0 if self._matches_energy(task, state) else 1
        not_in_progress = 0 if task.status == TaskStatus.IN_PROGRESS else 1

        low_mood = state.mood.value <= 2
        low_focus = state.focus.value <= 2

        if low_mood:
            is_gentle = (
                task.context in GENTLE_CONTEXTS
                or task.energy_level == EnergyLevel.LOW
            )
            mood_penalty = 0 if is_gentle else 1
        else:
            mood_penalty = 0

        if low_focus:
            if task.estimated_minutes <= 20 or bool(task.steps):
                focus_penalty = 0
            elif task.estimated_minutes <= 40:
                focus_penalty = 1
            else:
                focus_penalty = 2
            duration_rank = task.estimated_minutes
        else:
            focus_penalty = 0
            duration_rank = 0

        priority_rank = PRIORITY_RANK.get(task.priority, 1)
        if low_mood and task.energy_level != EnergyLevel.LOW:
            # Em humor baixo, evitar empurrar tarefas pesadas só por prioridade.
            priority_rank += 1

        return (
            energy_mismatch,
            not_in_progress,
            mood_penalty,
            focus_penalty,
            priority_rank,
            duration_rank,
            task.created_at,
        )

    def _explain_choice(
        self,
        task: Task,
        state: UserState,
        context: ExecutiveContext,
    ) -> str:
        """Explica em linguagem calma porque esta tarefa faz sentido agora."""
        reasons: list[str] = []

        if task.status == TaskStatus.IN_PROGRESS:
            reasons.append("já está em curso, logo exige menos esforço para recomeçar")

        if state.energy.value <= 2 and task.energy_level == EnergyLevel.LOW:
            reasons.append("pede pouca energia")
        elif self._matches_energy(task, state):
            reasons.append("ajusta-se ao teu nível de energia atual")

        if state.mood.value <= 2 and (
            task.context in GENTLE_CONTEXTS or task.energy_level == EnergyLevel.LOW
        ):
            reasons.append("é mais gentil para um dia de humor baixo")

        if state.focus.value <= 2 and task.estimated_minutes <= 25:
            reasons.append("é curta para facilitar o foco")

        if not reasons:
            return context.reason

        return "Escolhida para ti porque " + " e ".join(reasons) + "."
