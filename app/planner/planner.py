"""Planeador de tarefas do PetPals."""

from app.database.repositories.task_repository import TaskRepository
from app.executive.next_action import NextAction
from app.services.recommendation_service import RecommendationService
from app.user.user_state import UserState


class Planner:
    """Gera sugestões de tarefas adaptadas ao estado do utilizador."""

    def __init__(self):
        self.repository = TaskRepository()
        self.recommendation_service = RecommendationService()

    def suggest(self, state: UserState, user_id: int | None = None):
        """Sugere tarefas de acordo com o estado atual."""
        tasks = self.repository.get_pending_tasks(user_id=user_id)
        if not tasks:
            print("\n🐾 Não existem tarefas pendentes.")
            return None

        result = self.recommendation_service.recommend(tasks, state)
        if result is None:
            print("\n🐾 Nenhuma tarefa parece adequada para o teu estado atual.")
            return None

        task = result.task
        total_steps = len(task.steps) if task.steps else 1
        current_step = min(task.current_step + 1, total_steps) if task.steps else 1

        action = NextAction(
            title=task.title,
            reason=result.reason,
            estimated_minutes=task.estimated_minutes,
            cognitive_load=result.context.cognitive_load,
            confidence=0.90 if result.context.cognitive_load == "low" else 0.85,
            total_steps=total_steps,
            current_step=current_step,
            requires_break=result.context.breaks,
            show_only_next_step=True,
        )

        print(action)
        return action
