import pytest
from bi_contracts import QuerySpec, TimeRange
from pydantic import ValidationError


def test_time_range_requires_timezone_and_ordered_bounds() -> None:
    with pytest.raises(ValidationError, match="timezone"):
        TimeRange.model_validate(
            {"start": "2026-12-01T00:00:00", "end": "2026-12-02T00:00:00"}
        )

    with pytest.raises(ValidationError, match="before"):
        TimeRange.model_validate(
            {
                "start": "2026-12-02T00:00:00+08:00",
                "end": "2026-12-01T00:00:00+08:00",
            }
        )


def test_query_output_names_must_be_unique() -> None:
    with pytest.raises(ValidationError, match="unique"):
        QuerySpec.model_validate(
            {
                "model_ids": [{"model_id": "commerce"}],
                "metrics": [{"metric_id": "revenue"}],
                "dimensions": [{"name": "revenue"}],
            }
        )
