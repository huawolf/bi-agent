"""Deterministic schema-term mapping over retrieved semantic candidates."""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from bi_contracts import (
    RetrievalCandidate,
    RetrieverEntityType,
    SchemaAmbiguityGroup,
    SchemaCandidateRef,
    SchemaEntityMatch,
    SchemaMappingResult,
)


@dataclass(frozen=True)
class _Occurrence:
    start: int
    end: int
    mention: str
    normalized_mention: str
    strictness: str
    candidate: SchemaCandidateRef


class DeterministicSchemaMapper:
    """Match business terms exactly, preserving every authoritative ambiguity."""

    mapping_version = "deterministic-schema-mapping:v1"

    def map(
        self,
        question: str,
        candidates: Sequence[RetrievalCandidate],
        *,
        slot_values: Mapping[str, object] | None = None,
        slot_entities: Mapping[str, SchemaCandidateRef] | None = None,
        mention_entities: Mapping[str, SchemaCandidateRef] | None = None,
    ) -> SchemaMappingResult:
        candidate_by_ref = {
            _ref_key(_candidate_ref(candidate)): candidate for candidate in candidates
        }
        candidate_terms = _candidate_terms(candidates)

        match_groups: list[SchemaEntityMatch] = []
        match_groups.extend(
            _map_segment(
                question,
                candidate_terms=candidate_terms,
                slot=None,
            )
        )
        for slot, raw_value in (slot_values or {}).items():
            if slot == "question" or not isinstance(raw_value, str):
                continue
            if not raw_value.strip():
                continue
            match_groups.extend(
                _map_segment(
                    raw_value,
                    candidate_terms=candidate_terms,
                    slot=slot,
                )
            )

        explicit_model_ids = _explicit_model_ids(match_groups)
        inferred_model_ids = _inferred_model_ids(
            match_groups,
            candidate_by_ref,
        )
        scope_model_ids = explicit_model_ids or inferred_model_ids
        normalized_mention_entities = {
            _normalize_text(mention): entity
            for mention, entity in (mention_entities or {}).items()
            if _normalize_text(mention)
        }
        scoped_matches: list[SchemaEntityMatch] = []
        for match in match_groups:
            selected_entity = (
                slot_entities.get(match.slot)
                if match.slot is not None and slot_entities is not None
                else None
            )
            if selected_entity is None and match.slot is None:
                selected_entity = normalized_mention_entities.get(
                    _normalize_text(match.mention)
                )
            if (
                selected_entity is None
                and slot_entities
                and not normalized_mention_entities
            ):
                match_types = {candidate.entity_type for candidate in match.candidates}
                compatible_entities = [
                    entity
                    for entity in slot_entities.values()
                    if entity.entity_type in match_types
                ]
                if len(compatible_entities) == 1:
                    selected_entity = compatible_entities[0]
            if selected_entity is not None:
                candidates_for_match = [
                    item
                    for item in match.candidates
                    if _ref_key(item) == _ref_key(selected_entity)
                ]
            else:
                candidates_for_match = [
                    item
                    for item in match.candidates
                    if _candidate_allowed_for_models(
                        item,
                        candidate_by_ref.get(_ref_key(item)),
                        scope_model_ids,
                    )
                ]
            if not candidates_for_match:
                continue
            scoped_matches.append(
                match.model_copy(update={"candidates": candidates_for_match})
            )

        ambiguity_groups = [_ambiguity_group(match) for match in scoped_matches]
        return SchemaMappingResult(
            mapping_version=self.mapping_version,
            matches=scoped_matches,
            ambiguity_groups=[group for group in ambiguity_groups if group is not None],
            explicit_model_ids=explicit_model_ids,
            inferred_model_ids=inferred_model_ids,
        )


def _candidate_ref(candidate: RetrievalCandidate) -> SchemaCandidateRef:
    return SchemaCandidateRef(
        entity_type=candidate.entity_type,
        entity_id=candidate.entity_id,
        version=candidate.version,
    )


def _ref_key(ref: SchemaCandidateRef) -> tuple[str, str, int | None]:
    return (ref.entity_type.value, ref.entity_id, ref.version)


def _candidate_terms(
    candidates: Sequence[RetrievalCandidate],
) -> list[tuple[str, SchemaCandidateRef]]:
    terms: list[tuple[str, SchemaCandidateRef]] = []
    seen: set[tuple[str, str, str, int | None]] = set()
    for candidate in candidates:
        ref = _candidate_ref(candidate)
        metadata = candidate.metadata
        raw_terms: list[object] = [
            candidate.display_name,
            metadata.get("canonical_name"),
            metadata.get("english_name"),
        ]
        aliases = metadata.get("aliases", [])
        if isinstance(aliases, list):
            raw_terms.extend(aliases)
        for raw_term in raw_terms:
            if not isinstance(raw_term, str):
                continue
            term = raw_term.strip()
            if not term:
                continue
            key = (
                term.casefold(),
                ref.entity_type.value,
                ref.entity_id,
                ref.version,
            )
            if key in seen:
                continue
            seen.add(key)
            terms.append((term, ref))
    return terms


def _map_segment(
    text: str,
    *,
    candidate_terms: Sequence[tuple[str, SchemaCandidateRef]],
    slot: str | None,
) -> list[SchemaEntityMatch]:
    normalized_text, boundaries = _normalized_text_with_boundaries(text)
    occurrences: list[_Occurrence] = []
    for term, ref in candidate_terms:
        normalized_term = _normalize_text(term)
        if not normalized_term:
            continue
        for start, end in _find_occurrences(
            normalized_text,
            normalized_term,
        ):
            original_start = boundaries[start][0]
            original_end = boundaries[end - 1][1]
            original_mention = text[original_start:original_end]
            occurrences.append(
                _Occurrence(
                    start=original_start,
                    end=original_end,
                    mention=original_mention,
                    normalized_mention=normalized_term,
                    strictness=("strict" if original_mention == term else "normalized"),
                    candidate=ref,
                )
            )
    if not occurrences:
        return []

    by_span: dict[tuple[int, int], list[_Occurrence]] = {}
    for occurrence in occurrences:
        by_span.setdefault((occurrence.start, occurrence.end), []).append(occurrence)
    ordered_spans = sorted(
        by_span.items(),
        key=lambda item: (-(item[0][1] - item[0][0]), item[0][0]),
    )
    selected_spans: list[tuple[int, int]] = []
    for (start, end), _ in ordered_spans:
        if any(_overlaps((start, end), chosen) for chosen in selected_spans):
            continue
        selected_spans.append((start, end))

    matches: list[SchemaEntityMatch] = []
    for start, end in sorted(selected_spans):
        span_occurrences = by_span[(start, end)]
        refs = _unique_refs(item.candidate for item in span_occurrences)
        strictness = (
            "strict"
            if any(item.strictness == "strict" for item in span_occurrences)
            else "normalized"
        )
        matches.append(
            SchemaEntityMatch(
                mention=text[start:end],
                normalized_mention=_normalize_text(text[start:end]),
                start=start,
                end=end,
                strictness=strictness,
                slot=slot,
                candidates=refs,
            )
        )
    return matches


def _normalized_text_with_boundaries(
    text: str,
) -> tuple[str, list[tuple[int, int]]]:
    pieces: list[str] = []
    boundaries: list[tuple[int, int]] = []
    for index, character in enumerate(text):
        normalized = unicodedata.normalize("NFKC", character).casefold()
        for normalized_character in normalized:
            if normalized_character.isspace():
                if not pieces or pieces[-1] == " ":
                    continue
                pieces.append(" ")
                boundaries.append((index, index + 1))
                continue
            pieces.append(normalized_character)
            boundaries.append((index, index + 1))
    while pieces and pieces[0] == " ":
        pieces.pop(0)
        boundaries.pop(0)
    while pieces and pieces[-1] == " ":
        pieces.pop()
        boundaries.pop()
    return "".join(pieces), boundaries


def _normalize_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _find_occurrences(text: str, term: str) -> list[tuple[int, int]]:
    if not term:
        return []
    occurrences: list[tuple[int, int]] = []
    offset = 0
    while True:
        start = text.find(term, offset)
        if start < 0:
            break
        end = start + len(term)
        if _is_boundary_match(text, term, start, end):
            occurrences.append((start, end))
        offset = start + 1
    return occurrences


def _is_boundary_match(text: str, term: str, start: int, end: int) -> bool:
    if not term[0].isascii() or not term[0].isalnum():
        return True
    if not term[-1].isascii() or not term[-1].isalnum():
        return True
    if start > 0 and _is_ascii_token_character(text[start - 1]):
        return False
    if end < len(text) and _is_ascii_token_character(text[end]):
        return False
    return True


def _is_ascii_token_character(character: str) -> bool:
    return character.isascii() and (character.isalnum() or character == "_")


def _overlaps(left: tuple[int, int], right: tuple[int, int]) -> bool:
    return left[0] < right[1] and right[0] < left[1]


def _unique_refs(
    refs: Iterable[SchemaCandidateRef],
) -> list[SchemaCandidateRef]:
    result: list[SchemaCandidateRef] = []
    seen: set[tuple[str, str, int | None]] = set()
    for ref in refs:
        key = (ref.entity_type.value, ref.entity_id, ref.version)
        if key in seen:
            continue
        seen.add(key)
        result.append(ref)
    return sorted(
        result,
        key=lambda item: (
            item.entity_type.value,
            item.entity_id,
            item.version or 0,
        ),
    )


def _explicit_model_ids(
    matches: Sequence[SchemaEntityMatch],
) -> list[str]:
    model_ids: set[str] = set()
    for match in matches:
        if not match.candidates:
            continue
        if not all(
            item.entity_type is RetrieverEntityType.SEMANTIC_MODEL
            for item in match.candidates
        ):
            continue
        if len(match.candidates) == 1:
            model_ids.add(match.candidates[0].entity_id)
    return sorted(model_ids)


def _inferred_model_ids(
    matches: Sequence[SchemaEntityMatch],
    candidate_by_ref: Mapping[tuple[str, str, int | None], RetrievalCandidate],
) -> list[str]:
    model_ids: set[str] = set()
    saw_model_bearing_match = False
    for match in matches:
        if len(match.candidates) != 1:
            continue
        candidate = candidate_by_ref.get(_ref_key(match.candidates[0]))
        if candidate is None:
            continue
        model_id = candidate.metadata.get("model_id") or candidate.metadata.get(
            "semantic_model"
        )
        if not isinstance(model_id, str):
            continue
        saw_model_bearing_match = True
        model_ids.add(model_id)
    if not saw_model_bearing_match or len(model_ids) != 1:
        return []
    return sorted(model_ids)


def _candidate_allowed_for_models(
    ref: SchemaCandidateRef,
    candidate: RetrievalCandidate | None,
    explicit_model_ids: Sequence[str],
) -> bool:
    if not explicit_model_ids:
        return True
    if ref.entity_type is RetrieverEntityType.SEMANTIC_MODEL:
        return ref.entity_id in explicit_model_ids
    if candidate is None:
        return True
    metadata = candidate.metadata
    model_id = metadata.get("model_id") or metadata.get("semantic_model")
    return not isinstance(model_id, str) or model_id in explicit_model_ids


def _ambiguity_group(
    match: SchemaEntityMatch,
) -> SchemaAmbiguityGroup | None:
    if len(match.candidates) < 2:
        return None
    entity_types = {item.entity_type for item in match.candidates}
    return SchemaAmbiguityGroup(
        mention=match.mention,
        normalized_mention=match.normalized_mention,
        start=match.start,
        end=match.end,
        slot=match.slot,
        entity_type=next(iter(entity_types)) if len(entity_types) == 1 else None,
        candidates=match.candidates,
    )


__all__ = ["DeterministicSchemaMapper"]
