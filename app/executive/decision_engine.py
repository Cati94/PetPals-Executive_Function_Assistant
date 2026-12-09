from app.executive.executive_context import ExecutiveContext
from app.user.user_state import UserState


class DecisionEngine:
    """Calcula como o PetPals deve adaptar-se ao estado do utilizador."""

    def evaluate(self, state: UserState) -> ExecutiveContext:
        """Avalia energia, foco e humor para definir o contexto executivo."""
        context = ExecutiveContext()

        score = state.energy.value + state.focus.value + state.mood.value

        if score <= 6:
            context.task_size = "small"
            context.max_tasks = 1
            context.breaks = True
            context.cognitive_load = "low"
        elif score <= 10:
            context.task_size = "medium"
            context.max_tasks = 2
            context.breaks = True
            context.cognitive_load = "normal"
        else:
            context.task_size = "large"
            context.max_tasks = 5
            context.breaks = False
            context.cognitive_load = "high"

        context.reason = self._build_context_reason(state)
        return context

    @staticmethod
    def _build_context_reason(state: UserState) -> str:
        """Gera uma explicação calma baseada em energia, humor e foco."""
        notes: list[str] = []
        if state.energy.value <= 2:
            notes.append("energia baixa")
        if state.mood.value <= 2:
            notes.append("humor sensível")
        if state.focus.value <= 2:
            notes.append("foco reduzido")

        if not notes:
            if state.energy.value >= 4 and state.focus.value >= 4:
                return "Estás com boa energia e foco para avançar com tranquilidade."
            return "Estado equilibrado: uma tarefa de cada vez, ao teu ritmo."

        joined = ", ".join(notes)
        return f"Hoje notas {joined} — vamos privilegiar algo leve e em passos pequenos."
