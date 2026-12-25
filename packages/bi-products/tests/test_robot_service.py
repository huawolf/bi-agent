from datetime import datetime, timedelta, timezone
from pathlib import Path

from bi_contracts import (
    MetricRef,
    ModelRef,
    Principal,
    QuerySpec,
    RobotCapability,
    RobotCreateRequest,
    RobotDefinition,
)
from bi_products import RobotService
from sqlalchemy import create_engine


def test_scheduled_robot_runs_only_when_due(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'control.db'}")
    service = RobotService(engine)
    service.create(
        RobotCreateRequest(
            robot_id="scheduled_query",
            definition=RobotDefinition(
                name="定时查询",
                capability=RobotCapability.QUERY,
                query_spec=QuerySpec(
                    model_ids=[ModelRef(model_id="commerce")],
                    metrics=[MetricRef(metric_id="net_revenue")],
                ),
                interval_minutes=1,
            ),
        ),
        owner="scheduler@example.com",
    )
    executions = 0

    def executor(
        _definition: RobotDefinition, _principal: Principal | None
    ) -> dict[str, object]:
        nonlocal executions
        executions += 1
        return {"rows": []}

    started = datetime(2026, 12, 25, 1, 0, tzinfo=timezone.utc)
    first = service.run_due(executor, now=started)
    not_due = service.run_due(executor, now=started + timedelta(seconds=30))
    second = service.run_due(executor, now=started + timedelta(seconds=61))

    assert [run.robot_id for run in first] == ["scheduled_query"]
    assert not_due == []
    assert [run.robot_id for run in second] == ["scheduled_query"]
    assert executions == 2
    assert len(service.list_runs("scheduled_query")) == 2
