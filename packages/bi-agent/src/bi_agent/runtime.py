"""Execute digital robot definitions through shared BI capabilities."""

from bi_analysis import AnalysisService, ReportService
from bi_contracts import (
    BiAgentError,
    ChatRequest,
    KnowledgeQuestion,
    Principal,
    ReportGenerateRequest,
    RobotCapability,
    RobotDefinition,
)
from bi_knowledge import KnowledgeService

from bi_agent.chat import ChatService


class RobotRuntime:
    """Adapter from stored robot definitions to query, analysis, or report APIs."""

    def __init__(
        self,
        *,
        chat_service: ChatService,
        analysis_service: AnalysisService,
        report_service: ReportService,
        knowledge_service: KnowledgeService,
    ) -> None:
        self._chat = chat_service
        self._analysis = analysis_service
        self._reports = report_service
        self._knowledge = knowledge_service

    def execute(
        self,
        definition: RobotDefinition,
        principal: Principal | None,
    ) -> dict[str, object]:
        owner = principal.user_id if principal else None
        if definition.capability is RobotCapability.QUERY:
            if definition.query_spec is None:
                raise BiAgentError(
                    "robot_query_spec_required",
                    "Query robot requires a structured query_spec",
                    status_code=422,
                )
            turn = self._chat.execute(
                ChatRequest(
                    message=definition.instruction or definition.name,
                    query_spec=definition.query_spec,
                ),
                owner=owner,
                principal=principal,
            )
            return turn.model_dump(mode="json")
        if definition.capability is RobotCapability.ANALYSIS:
            if definition.comparison_request is None:
                raise BiAgentError(
                    "robot_comparison_required",
                    "Analysis robot requires comparison_request",
                    status_code=422,
                )
            result = self._analysis.compare(
                definition.comparison_request,
                principal=principal,
            )
            return result.model_dump(mode="json")
        if definition.capability is RobotCapability.REPORT:
            if definition.comparison_request is None:
                raise BiAgentError(
                    "robot_comparison_required",
                    "Report robot requires comparison_request",
                    status_code=422,
                )
            report = self._reports.generate(
                ReportGenerateRequest(
                    title=definition.name,
                    description=definition.description,
                    analysis=definition.comparison_request,
                ),
                owner=owner,
                principal=principal,
            )
            return report.model_dump(mode="json")
        if definition.capability is RobotCapability.KNOWLEDGE:
            answer = self._knowledge.ask(
                KnowledgeQuestion(question=definition.instruction or definition.name)
            )
            return answer.model_dump(mode="json")
        raise BiAgentError(
            "robot_capability_unsupported",
            f"Unsupported robot capability: {definition.capability.value}",
            status_code=422,
        )
