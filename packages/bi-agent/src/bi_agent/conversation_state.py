"""Structured, revisioned conversation state and its persistence."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone

from bi_contracts import (
    BiAgentError,
    ChatMode,
    ChatRequest,
    ChatTurn,
    ClarificationOption,
    ClarificationRequest,
    ConflictError,
    ConversationAction,
    ConversationContext,
    ConversationSlotValue,
    NotFoundError,
    RetrieverEntityType,
    SchemaCandidateRef,
)
from sqlalchemy import JSON, Column, DateTime, Integer, MetaData, String, Table, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

state_metadata = MetaData()

conversation_states = Table(
    "conversation_states",
    state_metadata,
    Column("conversation_id", String(36), primary_key=True),
    Column("owner", String(128)),
    Column("revision", Integer, nullable=False),
    Column("state", JSON, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)


@dataclass(frozen=True)
class ConversationTurnState:
    """The next working state and the question that should be planned."""

    context: ConversationContext
    question: str
    resumed_slot: str | None = None


class ConversationStateManager:
    """Apply deterministic fill, override, and reset operations to slot state."""

    def begin_turn(
        self,
        current: ConversationContext,
        request: ChatRequest,
        *,
        mode: ChatMode,
        has_explicit_plan: bool,
    ) -> ConversationTurnState:
        _validate_expected_revision(current, request)
        resumed = _should_resume_clarification(
            current,
            request,
            has_explicit_plan=has_explicit_plan,
        )
        if request.conversation_action is ConversationAction.ANSWER and resumed is None:
            raise ConflictError(
                "clarification_required",
                "当前会话没有可回答的待确认问题",
            )
        if resumed is not None:
            return self._fill_pending_slot(current, request, resumed)

        reset = request.conversation_action in {
            ConversationAction.NEW_QUESTION,
            ConversationAction.RESET,
        }
        working = ConversationContext(
            conversation_id=current.conversation_id,
            state_revision=current.state_revision + 1,
            active_question=request.message,
            mode=mode,
            resolved_slots={
                "question": ConversationSlotValue(
                    value=request.message,
                    source="question",
                )
            },
            answered_slots=[],
            pending_clarification=None,
            active_query_spec=None if reset else current.active_query_spec,
            active_comparison_request=(
                None if reset else current.active_comparison_request
            ),
            last_successful_turn_id=(
                None if reset else current.last_successful_turn_id
            ),
            recent_turns=[] if reset else current.recent_turns,
        )
        return ConversationTurnState(context=working, question=request.message)

    def with_clarification(
        self,
        working: ConversationContext,
        *,
        question_id: str,
        mode: ChatMode,
        error: BiAgentError,
        original_message: str,
    ) -> ConversationContext:
        options = _clarification_options(error)
        base_slot = str(error.details.get("slot") or _slot_from_error(error.code))
        mention = _clarification_mention(error)
        slot = _unique_clarification_slot(
            working,
            base_slot,
            mention=mention,
        )
        pending = ClarificationRequest(
            clarification_id=question_id,
            question_id=question_id,
            reason_code=error.code,
            slot=slot,
            mention=mention,
            message=error.message,
            original_message=original_message,
            mode=mode,
            options=options,
            state_revision=working.state_revision,
        )
        return working.model_copy(
            update={
                "active_question": original_message,
                "mode": mode,
                "pending_clarification": pending,
            }
        )

    def with_success(
        self,
        working: ConversationContext,
        turn: ChatTurn,
        *,
        mode: ChatMode,
    ) -> ConversationContext:
        return working.model_copy(
            update={
                "mode": mode,
                "pending_clarification": None,
                "active_query_spec": (
                    turn.query_spec
                    if turn.query_spec is not None
                    else working.active_query_spec
                ),
                "active_comparison_request": (
                    turn.comparison_request
                    if turn.comparison_request is not None
                    else working.active_comparison_request
                ),
                "last_successful_turn_id": turn.turn_id,
            }
        )

    def _fill_pending_slot(
        self,
        current: ConversationContext,
        request: ChatRequest,
        pending: ClarificationRequest,
    ) -> ConversationTurnState:
        expected_question_id = pending.question_id or pending.clarification_id
        if request.question_id and request.question_id != expected_question_id:
            raise ConflictError(
                "clarification_question_mismatch",
                "本次回答对应的不是当前待确认问题",
            )
        answer = _slot_value_from_answer(request, pending)
        if pending.mention is not None:
            answer = answer.model_copy(update={"mention": pending.mention})
        resolved_slots = dict(current.resolved_slots)
        resolved_slots[pending.slot] = answer
        if request.mode is ChatMode.AUTO:
            mode = pending.mode
        else:
            mode = request.mode
        working = current.model_copy(
            update={
                "state_revision": current.state_revision + 1,
                "active_question": (
                    current.active_question or pending.original_message
                ),
                "mode": mode,
                "resolved_slots": resolved_slots,
                "answered_slots": list(
                    dict.fromkeys([*current.answered_slots, pending.slot])
                ),
                "pending_clarification": None,
            }
        )
        return ConversationTurnState(
            context=working,
            question=current.active_question or pending.original_message,
            resumed_slot=pending.slot,
        )


class ConversationStateStore:
    """Persist conversation state with optimistic revision checks."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        state_metadata.create_all(engine)

    def load(
        self,
        conversation_id: str,
        *,
        owner: str | None,
    ) -> ConversationContext:
        with Session(self._engine) as session:
            row = (
                session.execute(
                    conversation_states.select().where(
                        conversation_states.c.conversation_id == conversation_id
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            return ConversationContext(conversation_id=conversation_id)
        row_owner = row["owner"]
        if owner is not None and str(row_owner) != owner:
            raise NotFoundError(
                "conversation_not_found",
                f"Conversation {conversation_id} not found",
            )
        return ConversationContext.model_validate(row["state"])

    def save(
        self,
        context: ConversationContext,
        *,
        owner: str | None,
        expected_revision: int,
    ) -> None:
        if context.state_revision != expected_revision + 1:
            raise BiAgentError(
                "invalid_conversation_state_revision",
                "会话状态版本必须递增 1",
                status_code=500,
            )
        now = datetime.now(timezone.utc)
        payload = context.model_dump(mode="json")
        with Session(self._engine) as session:
            existing = (
                session.execute(
                    conversation_states.select().where(
                        conversation_states.c.conversation_id == context.conversation_id
                    )
                )
                .mappings()
                .one_or_none()
            )
            if existing is None:
                if expected_revision != 0:
                    raise ConflictError(
                        "conversation_state_conflict",
                        "会话状态已被其他请求更新，请刷新后重试",
                    )
                try:
                    session.execute(
                        conversation_states.insert().values(
                            conversation_id=context.conversation_id,
                            owner=owner,
                            revision=context.state_revision,
                            state=payload,
                            updated_at=now,
                        )
                    )
                    session.commit()
                    return
                except IntegrityError as exc:
                    session.rollback()
                    raise ConflictError(
                        "conversation_state_conflict",
                        "会话状态已被其他请求更新，请刷新后重试",
                    ) from exc

            row_owner = existing["owner"]
            if owner is not None and str(row_owner) != owner:
                raise NotFoundError(
                    "conversation_not_found",
                    f"Conversation {context.conversation_id} not found",
                )
            result = session.execute(
                update(conversation_states)
                .where(
                    conversation_states.c.conversation_id == context.conversation_id,
                    conversation_states.c.revision == expected_revision,
                )
                .values(
                    owner=owner if owner is not None else row_owner,
                    revision=context.state_revision,
                    state=payload,
                    updated_at=now,
                )
            )
            if getattr(result, "rowcount", 0) != 1:
                session.rollback()
                raise ConflictError(
                    "conversation_state_conflict",
                    "会话状态已被其他请求更新，请刷新后重试",
                )
            session.commit()


def _validate_expected_revision(
    current: ConversationContext,
    request: ChatRequest,
) -> None:
    if (
        request.state_revision is not None
        and request.state_revision != current.state_revision
    ):
        raise ConflictError(
            "conversation_state_conflict",
            "会话状态已被其他请求更新，请刷新后重试",
        )


def _should_resume_clarification(
    current: ConversationContext,
    request: ChatRequest,
    *,
    has_explicit_plan: bool,
) -> ClarificationRequest | None:
    pending = current.pending_clarification
    if (
        pending is None
        or has_explicit_plan
        or request.conversation_action
        in {ConversationAction.NEW_QUESTION, ConversationAction.RESET}
    ):
        return None
    if request.conversation_action is ConversationAction.ANSWER:
        return pending
    if request.answers or request.question_id:
        return pending
    if request.mode is ChatMode.AUTO or request.mode is pending.mode:
        return pending
    return None


def _raw_clarification_answer(request: ChatRequest, slot: str) -> str:
    if request.answers:
        answer = request.answers.get(slot)
        if not isinstance(answer, str) or not answer.strip():
            raise BiAgentError(
                "clarification_answer_invalid",
                f"回答必须填写槽位 {slot}",
                status_code=422,
            )
        return answer.strip()
    answer = request.message.strip()
    if not answer:
        raise BiAgentError(
            "clarification_answer_invalid",
            "请填写用于澄清问题的内容",
            status_code=422,
        )
    return answer


def _slot_value_from_answer(
    request: ChatRequest,
    pending: ClarificationRequest,
) -> ConversationSlotValue:
    raw_answer = _raw_clarification_answer(request, pending.slot)
    matching_options = [
        option
        for option in pending.options
        if raw_answer in {option.option_id, option.label}
    ]
    if len(matching_options) != 1:
        return ConversationSlotValue(value=raw_answer, source="answer")
    option = matching_options[0]
    entity = None
    if option.entity_type is not None and option.entity_id is not None:
        entity = SchemaCandidateRef(
            entity_type=RetrieverEntityType(option.entity_type),
            entity_id=option.entity_id,
            version=option.version,
        )
    return ConversationSlotValue(
        value=option.label,
        source="selected_option",
        entity=entity,
    )


def _clarification_options(error: BiAgentError) -> list[ClarificationOption]:
    raw_options = error.details.get("options", [])
    if not isinstance(raw_options, list):
        return []
    return [
        ClarificationOption.model_validate(item)
        for item in raw_options
        if isinstance(item, dict)
    ]


def _clarification_mention(error: BiAgentError) -> str | None:
    mention = error.details.get("mention")
    if isinstance(mention, str) and mention.strip():
        return mention.strip()
    for key in ("mentions", "terms"):
        values = error.details.get(key)
        if not isinstance(values, list):
            continue
        first = next(
            (item.strip() for item in values if isinstance(item, str) and item.strip()),
            None,
        )
        if first is not None:
            return first
    return None


def _unique_clarification_slot(
    context: ConversationContext,
    slot: str,
    *,
    mention: str | None,
) -> str:
    existing = context.resolved_slots.get(slot)
    if existing is None or slot == "question":
        return slot
    if (
        mention is not None
        and existing.mention is not None
        and _normalized_mention(existing.mention) == _normalized_mention(mention)
    ):
        return slot

    suffix = _normalized_mention(mention) if mention is not None else ""
    if not suffix:
        suffix = str(len(context.resolved_slots) + 1)
    candidate = f"{slot}:{suffix}"
    counter = 2
    while candidate in context.resolved_slots:
        candidate = f"{slot}:{suffix}:{counter}"
        counter += 1
    return candidate


def _normalized_mention(value: str) -> str:
    return "".join(
        character
        for character in unicodedata.normalize("NFKC", value).casefold()
        if not character.isspace()
    )


_CLARIFICATION_SLOTS = {
    "ambiguous_dimension_binding": "dimension",
    "candidate_judgment_ambiguous": "semantic_entity",
    "comparison_period_required": "comparison_period",
    "dimension_not_found": "dimension",
    "distribution_dimension_required": "dimension",
    "dimension_value_binding_incomplete": "dimension_value",
    "metric_required": "metric",
    "question_not_understood": "question",
    "ranking_dimension_required": "dimension",
    "ranking_order_required": "order_by",
    "resolved_slot_candidate_unavailable": "semantic_entity",
    "semantic_binding_incomplete": "required_slots",
    "semantic_clarification_required": "semantic_entity",
    "semantic_model_incomplete": "semantic_model",
    "trend_time_dimension_required": "time_dimension",
}


def _slot_from_error(code: str) -> str:
    return _CLARIFICATION_SLOTS.get(code, "required_info")


__all__ = [
    "ConversationStateManager",
    "ConversationStateStore",
    "ConversationTurnState",
]
