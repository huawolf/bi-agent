"""Deterministic Chinese/English relative-time resolution."""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from bi_contracts import ResolvedComparisonScope, ResolvedTimeScope

RULE_VERSION = "time-rules:v1"

_RELATIVE_DAYS = re.compile(
    r"(?:最近|近|过去)\s*(\d{1,3})\s*(?:天|日)|last\s*(\d{1,3})\s*days?",
    re.IGNORECASE,
)
_EXPLICIT_RANGE = re.compile(
    r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?"
    r"\s*(?:到|至|~|-)\s*"
    r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?"
)


class DeterministicTimeParser:
    """Resolve supported time phrases against an explicit local calendar."""

    def __init__(
        self,
        *,
        timezone: str = "Asia/Shanghai",
        today: date | None = None,
    ) -> None:
        self.timezone = timezone
        self._zone = ZoneInfo(timezone)
        self._today = today or datetime.now(self._zone).date()

    def parse(self, question: str) -> ResolvedTimeScope | None:
        normalized = question.strip().lower()
        explicit = _EXPLICIT_RANGE.search(normalized)
        if explicit is not None:
            start = date(
                int(explicit.group(1)),
                int(explicit.group(2)),
                int(explicit.group(3)),
            )
            end = date(
                int(explicit.group(4)),
                int(explicit.group(5)),
                int(explicit.group(6)),
            )
            return self._scope(
                start,
                end,
                source_phrase=explicit.group(0),
            )

        recent = _RELATIVE_DAYS.search(normalized)
        if recent is not None:
            days = int(recent.group(1) or recent.group(2))
            start = self._today - timedelta(days=days - 1)
            end = self._today + timedelta(days=1)
            return self._scope(start, end, source_phrase=recent.group(0))

        phrases = (
            (("今天", "今日", "today"), self._today, self._today + timedelta(days=1)),
            (
                ("昨天", "昨日", "yesterday"),
                self._today - timedelta(days=1),
                self._today,
            ),
            (("本周", "这周", "this week"), *_week_bounds(self._today)),
            (
                ("上周", "last week"),
                *_week_bounds(self._today - timedelta(days=7)),
            ),
            (("本月", "这个月", "this month"), *_month_bounds(self._today)),
            (
                ("上月", "上个月", "last month"),
                *_month_bounds(_shift_month(self._today, -1)),
            ),
            (("本季度", "这个季度", "this quarter"), *_quarter_bounds(self._today)),
            (
                ("上季度", "上个季度", "last quarter"),
                *_quarter_bounds(_shift_quarter(self._today, -1)),
            ),
        )
        for phrase_list, start, end in phrases:
            matched = next(
                (phrase for phrase in phrase_list if phrase in normalized),
                None,
            )
            if matched is not None:
                return self._scope(start, end, source_phrase=matched)
        return None

    def comparison_for(self, question: str) -> ResolvedComparisonScope | None:
        normalized = question.strip().lower()
        current = self.parse(question)
        if current is not None:
            current_start = current.start.astimezone(self._zone).date()
            current_end = current.end.astimezone(self._zone).date()
            duration = current_end - current_start
            if any(token in normalized for token in ("本周", "this week")):
                baseline_start, baseline_end = _week_bounds(
                    current_start - timedelta(days=7)
                )
            elif any(token in normalized for token in ("上周", "last week")):
                baseline_start, baseline_end = _week_bounds(
                    current_start - timedelta(days=7)
                )
            elif any(token in normalized for token in ("本月", "this month")):
                baseline_start, baseline_end = _month_bounds(
                    _shift_month(current_start, -1)
                )
            elif any(token in normalized for token in ("上月", "last month")):
                baseline_start, baseline_end = _month_bounds(
                    _shift_month(current_start, -1)
                )
            else:
                baseline_start = current_start - duration
                baseline_end = current_start
            baseline = self._scope(baseline_start, baseline_end)
            return ResolvedComparisonScope(
                current=current,
                baseline=baseline,
                comparison_type=(
                    "year_over_year"
                    if "同比" in normalized
                    else "week_over_week"
                    if any(token in normalized for token in ("环比", "本周", "上周"))
                    else "period_over_period"
                ),
            )
        if any(
            token in normalized for token in ("同比", "环比", "相比", "对比", "变化")
        ):
            current_start, current_end = _month_bounds(self._today)
            baseline_bounds = (
                _month_bounds(_shift_month(self._today, -12))
                if "同比" in normalized
                else _month_bounds(_shift_month(self._today, -1))
            )
            return ResolvedComparisonScope(
                current=self._scope(current_start, current_end),
                baseline=self._scope(*baseline_bounds),
                comparison_type=(
                    "year_over_year" if "同比" in normalized else "period_over_period"
                ),
            )
        return None

    def _scope(
        self,
        start: date,
        end: date,
        *,
        source_phrase: str | None = None,
    ) -> ResolvedTimeScope:
        return ResolvedTimeScope(
            start=datetime.combine(start, time.min, tzinfo=self._zone),
            end=datetime.combine(end, time.min, tzinfo=self._zone),
            timezone=self.timezone,
            source_phrase=source_phrase,
            rule_version=RULE_VERSION,
        )


def _week_bounds(day: date) -> tuple[date, date]:
    start = day - timedelta(days=day.weekday())
    return start, start + timedelta(days=7)


def _month_bounds(day: date) -> tuple[date, date]:
    start = day.replace(day=1)
    return start, _shift_month(start, 1)


def _quarter_bounds(day: date) -> tuple[date, date]:
    month = ((day.month - 1) // 3) * 3 + 1
    start = date(day.year, month, 1)
    return start, _shift_quarter(start, 1)


def _shift_month(day: date, months: int) -> date:
    month_index = day.year * 12 + (day.month - 1) + months
    year, month_zero = divmod(month_index, 12)
    return date(year, month_zero + 1, 1)


def _shift_quarter(day: date, quarters: int) -> date:
    return _shift_month(day, quarters * 3)
