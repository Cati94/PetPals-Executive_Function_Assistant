from app.database.repositories.project_repository import ProjectRepository


class ProjectService:
    """Lógica de negócio de projetos."""

    def __init__(self):
        self.repository = ProjectRepository()

    def create_project(
        self,
        name: str,
        user_id: int,
        description: str = "",
    ):
        return self.repository.create(
            name=name,
            user_id=user_id,
            description=description,
        )

    def list_projects(self, user_id: int | None = None):
        return self.repository.list_all(user_id=user_id)
