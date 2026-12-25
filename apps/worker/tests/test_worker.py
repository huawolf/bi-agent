from datetime import date
from pathlib import Path

from bi_agent import DeterministicQuestionPlanner
from bi_agent_api.runtime import build_runtime
from bi_agent_api.settings import Settings
from bi_agent_worker.main import run_once
from bi_contracts import (
    RobotCapability,
    RobotCreateRequest,
    RobotDefinition,
)
from bi_products import RobotService
from sqlalchemy import create_engine


def test_worker_runs_seeded_composition_with_due_robot(tmp_path: Path) -> None:
    settings = Settings(
        control_database_url=f"sqlite:///{tmp_path / 'control.db'}",
        duckdb_path=tmp_path / "analytics.duckdb",
    )
    runtime = build_runtime(settings)
    runtime.close()

    engine = create_engine(settings.control_database_url)
    robot_service = RobotService(engine)
    planner = DeterministicQuestionPlanner(clock=lambda: date(2026, 12, 25))
    robot_service.create(
        RobotCreateRequest(
            robot_id="worker_weekly_query",
            definition=RobotDefinition(
                name="Worker 周度查询",
                capability=RobotCapability.QUERY,
                query_spec=planner.plan("按渠道查看上周净收入"),
                interval_minutes=1,
            ),
        ),
        owner="portal@bi-agent.local",
    )
    engine.dispose()

    first = run_once(settings)
    not_due = run_once(settings)

    assert [run["robot_id"] for run in first] == ["worker_weekly_query"]
    assert first[0]["status"] == "succeeded"
    assert not_due == []
