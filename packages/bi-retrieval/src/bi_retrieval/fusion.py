"""Weighted reciprocal-rank fusion with type budgets and candidate protection."""

from __future__ import annotations

from dataclasses import dataclass, field

from bi_contracts import (
    ChannelResult,
    RetrievalCandidate,
    RetrievalRequest,
    RetrieverEntityType,
)


@dataclass(frozen=True)
class RRFConfig:
    """Versioned parameters that participate in offline evaluation."""

    k: int = 60
    channel_weights: dict[str, float] = field(
        default_factory=lambda: {
            "alias_exact": 2.0,
            "bm25": 1.0,
            "vector": 1.0,
            "dimension_value": 1.0,
            "context": 0.5,
        }
    )
    default_weight: float = 1.0
    max_same_name_per_type: int = 3
    revision: str = "rrf-v1"

    def weight(self, channel: str) -> float:
        return self.channel_weights.get(channel, self.default_weight)


class CandidateFuser:
    """Fuse channel ranks without comparing incompatible raw scores."""

    def __init__(self, config: RRFConfig | None = None) -> None:
        self.config = config or RRFConfig()

    def fuse(
        self,
        request: RetrievalRequest,
        channel_results: list[ChannelResult],
    ) -> list[RetrievalCandidate]:
        grouped: dict[tuple[str, str, int | None], _FusionRecord] = {}
        for result in channel_results:
            if result.error_code is not None:
                continue
            for candidate in result.candidates:
                if candidate.entity_type not in request.entity_types:
                    continue
                key = candidate.identity_key
                record = grouped.setdefault(
                    key,
                    _FusionRecord(candidate=candidate),
                )
                previous_rank = record.channel_ranks.get(candidate.channel)
                if previous_rank is None or candidate.channel_rank < previous_rank:
                    record.channel_ranks[candidate.channel] = candidate.channel_rank
                    record.channel_raw_scores[candidate.channel] = candidate.raw_score
                if candidate.channel not in record.channel_badges:
                    record.channel_badges.append(candidate.channel)
                if candidate.channel == "alias_exact":
                    record.exact_protected = True
                record.fusion_score += self.config.weight(candidate.channel) / (
                    self.config.k + candidate.channel_rank
                )

        by_type: dict[RetrieverEntityType, list[_FusionRecord]] = {}
        for record in grouped.values():
            by_type.setdefault(record.candidate.entity_type, []).append(record)

        fused: list[RetrievalCandidate] = []
        for entity_type, records in by_type.items():
            records.sort(
                key=lambda item: (
                    not item.exact_protected,
                    -item.fusion_score,
                    item.candidate.entity_id,
                )
            )
            selected: list[_FusionRecord] = []
            name_counts: dict[str, int] = {}
            for record in records:
                candidate = record.candidate
                display_key = candidate.display_name.casefold()
                current_count = name_counts.get(display_key, 0)
                protected = record.exact_protected
                if (
                    not protected
                    and current_count >= self.config.max_same_name_per_type
                ):
                    continue
                selected.append(record)
                name_counts[display_key] = current_count + 1
                if len(selected) >= request.limit_for(entity_type):
                    break

            for rank, record in enumerate(selected, start=1):
                candidate = record.candidate
                ranks = record.channel_ranks
                raw_scores = record.channel_raw_scores
                badges = record.channel_badges
                primary_channel = min(
                    ranks,
                    key=lambda channel: (
                        int(ranks[channel]),
                        -self.config.weight(channel),
                    ),
                )
                metadata = dict(candidate.metadata)
                metadata.update(
                    {
                        "fusion_score": record.fusion_score,
                        "fusion_rank": rank,
                        "channel_ranks": ranks,
                        "channel_badges": badges,
                        "exact_protected": record.exact_protected,
                    }
                )
                diagnostics = dict(candidate.diagnostics)
                diagnostics["fusion_config_revision"] = self.config.revision
                fused.append(
                    candidate.model_copy(
                        update={
                            "channel": primary_channel,
                            "channel_rank": int(ranks[primary_channel]),
                            "raw_score": float(raw_scores[primary_channel]),
                            "metadata": metadata,
                            "diagnostics": diagnostics,
                        }
                    )
                )
        return fused


RRFFusion = CandidateFuser


@dataclass
class _FusionRecord:
    candidate: RetrievalCandidate
    channel_ranks: dict[str, int] = field(default_factory=dict)
    channel_raw_scores: dict[str, float] = field(default_factory=dict)
    channel_badges: list[str] = field(default_factory=list)
    exact_protected: bool = False
    fusion_score: float = 0.0
