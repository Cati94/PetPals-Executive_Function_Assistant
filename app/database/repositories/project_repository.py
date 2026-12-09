from sqlalchemy import select

from app.database.models import Project
from app.database.session import get_session


class ProjectRepository:
    """Operações sobre projetos, isoladas por utilizador."""

    def create(
        self,
        name: str,
        user_id: int,
        description: str = "",
    ) -> Project:
        project = Project(
            user_id=user_id,
            name=name,
            description=description,
        )

        with get_session() as session:
            session.add(project)
            session.commit()
            session.refresh(project)
            return project

    def list_all(self, user_id: int | None = None) -> list[Project]:
        with get_session() as session:
            stmt = select(Project).order_by(Project.created_at)
            if user_id is not None:
                stmt = stmt.where(Project.user_id == user_id)
            return list(session.scalars(stmt).all())
