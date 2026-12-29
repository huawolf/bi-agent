"""Persistent per-user choices for the personal data dashboard."""

from datetime import datetime, timezone

from bi_contracts import (
    PersonalDashboardSettings,
    PersonalDashboardSettingsUpdate,
)
from sqlalchemy import JSON, Column, DateTime, MetaData, String, Table
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

metadata = MetaData()

personal_dashboard_settings = Table(
    "personal_dashboard_settings",
    metadata,
    Column("tenant_id", String(128), primary_key=True),
    Column("user_id", String(320), primary_key=True),
    Column("dashboard_ids", JSON, nullable=False),
    Column("robot_ids", JSON, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)


class PersonalDashboardSettingsService:
    """Store display selections without caching authorization decisions."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        metadata.create_all(engine)

    def get(self, *, tenant_id: str, user_id: str) -> PersonalDashboardSettings:
        with Session(self.engine) as session:
            row = (
                session.execute(
                    personal_dashboard_settings.select().where(
                        (personal_dashboard_settings.c.tenant_id == tenant_id)
                        & (personal_dashboard_settings.c.user_id == user_id)
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            return PersonalDashboardSettings()
        return PersonalDashboardSettings(
            dashboard_ids=list(row["dashboard_ids"]),
            robot_ids=list(row["robot_ids"]),
            configured=True,
            updated_at=row["updated_at"],
        )

    def update(
        self,
        request: PersonalDashboardSettingsUpdate,
        *,
        tenant_id: str,
        user_id: str,
    ) -> PersonalDashboardSettings:
        dashboard_ids = list(dict.fromkeys(request.dashboard_ids))
        robot_ids = list(dict.fromkeys(request.robot_ids))
        updated_at = datetime.now(timezone.utc)
        with Session(self.engine) as session:
            existing = session.execute(
                personal_dashboard_settings.select().where(
                    (personal_dashboard_settings.c.tenant_id == tenant_id)
                    & (personal_dashboard_settings.c.user_id == user_id)
                )
            ).one_or_none()
            values = {
                "dashboard_ids": dashboard_ids,
                "robot_ids": robot_ids,
                "updated_at": updated_at,
            }
            if existing is None:
                session.execute(
                    personal_dashboard_settings.insert().values(
                        tenant_id=tenant_id,
                        user_id=user_id,
                        **values,
                    )
                )
            else:
                session.execute(
                    personal_dashboard_settings.update()
                    .where(
                        (personal_dashboard_settings.c.tenant_id == tenant_id)
                        & (personal_dashboard_settings.c.user_id == user_id)
                    )
                    .values(**values)
                )
            session.commit()
        return PersonalDashboardSettings(
            dashboard_ids=dashboard_ids,
            robot_ids=robot_ids,
            configured=True,
            updated_at=updated_at,
        )

    def remove_dashboard(self, dashboard_id: str, *, tenant_id: str) -> None:
        """Remove a deleted dashboard from every user's display choices."""
        updated_at = datetime.now(timezone.utc)
        with Session(self.engine) as session:
            rows = (
                session.execute(
                    personal_dashboard_settings.select().where(
                        personal_dashboard_settings.c.tenant_id == tenant_id
                    )
                )
                .mappings()
                .all()
            )
            for row in rows:
                dashboard_ids = list(row["dashboard_ids"])
                if dashboard_id not in dashboard_ids:
                    continue
                session.execute(
                    personal_dashboard_settings.update()
                    .where(
                        (personal_dashboard_settings.c.tenant_id == tenant_id)
                        & (personal_dashboard_settings.c.user_id == row["user_id"])
                    )
                    .values(
                        dashboard_ids=[
                            item for item in dashboard_ids if item != dashboard_id
                        ],
                        updated_at=updated_at,
                    )
                )
            session.commit()
