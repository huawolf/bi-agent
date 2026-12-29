"""FastAPI application assembly."""

from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager

from bi_agent import ChatService, QuestionPlanner
from bi_contracts import (
    AccessCapability,
    AccessGroup,
    AccessGroupCreateRequest,
    AccessGroupMember,
    AccessGroupMemberCreateRequest,
    AccessRequirement,
    AnalysisBlock,
    AuthSession,
    BiAgentError,
    CatalogSnapshot,
    ChatAnalysisSaveRequest,
    ChatAvailability,
    ChatRequest,
    ChatTurn,
    ComparisonRequest,
    Conversation,
    ConversationSummary,
    CustomDashboardDetail,
    CustomDashboardSummary,
    DashboardCreateRequest,
    DashboardDraft,
    DashboardDraftUpdate,
    DashboardPublishRequest,
    DashboardVersion,
    DashboardWidget,
    DataAccessGrant,
    DataAccessGrantCreateRequest,
    DataProductCreateRequest,
    DataProductPublishRequest,
    DataProductVersion,
    DataSource,
    EffectiveAccessSummary,
    EmbeddingSettings,
    EmbeddingSettingsUpdateRequest,
    KnowledgeAnswer,
    KnowledgeDocument,
    KnowledgeDocumentCreateRequest,
    KnowledgeQuestion,
    LineageGraph,
    LlmSettings,
    LlmSettingsUpdateRequest,
    LoginRequest,
    MaterializationRun,
    MetricCreateRequest,
    MetricDraft,
    MetricDraftUpdate,
    MetricPublishRequest,
    MetricVersion,
    PersonalDashboardSettings,
    PersonalDashboardSettingsUpdate,
    PolicyResourceType,
    Principal,
    QueryRun,
    QuerySpec,
    ReportBlock,
    ReportDocument,
    ReportGenerateRequest,
    ResourcePolicy,
    ResourcePolicyCreateRequest,
    ResultSet,
    Robot,
    RobotCapability,
    RobotCreateRequest,
    RobotDefinition,
    RobotRun,
    RowPolicy,
    RowPolicyCreateRequest,
    SavedView,
    SaveViewRequest,
    SemanticModelDefinition,
    SemanticModelVersion,
    TransformationModel,
    TransformationModelCreateRequest,
    UnauthorizedError,
    UserAccount,
)
from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.responses import Response

from bi_agent_api.embedding_runtime import OPENROUTER_BASE_URL
from bi_agent_api.runtime import Runtime, build_runtime
from bi_agent_api.settings import Settings


def create_app(
    settings: Settings | None = None,
    question_planner: QuestionPlanner | None = None,
) -> FastAPI:
    resolved = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        runtime = build_runtime(resolved, planner=question_planner)
        application.state.runtime = runtime
        try:
            yield
        finally:
            runtime.close()

    application = FastAPI(
        title="bi-agent API",
        version="0.3.0",
        lifespan=lifespan,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved.web_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-User-Id",
            "X-Role",
            "X-Tenant-Id",
        ],
    )

    @application.middleware("http")
    async def authenticate_request(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if request.method == "OPTIONS" or _is_public_path(request.url.path):
            return await call_next(request)
        runtime: Runtime = request.app.state.runtime
        authorization = request.headers.get("Authorization")
        try:
            if authorization is not None:
                scheme, separator, token = authorization.partition(" ")
                if scheme.lower() != "bearer" or not separator or not token.strip():
                    raise UnauthorizedError(
                        "invalid_authorization",
                        "Authorization header must use the Bearer scheme",
                    )
                request.state.authenticated_principal = (
                    runtime.auth_service.authenticate(token.strip())
                )
            elif resolved.require_auth:
                raise UnauthorizedError(
                    "authentication_required",
                    "A bearer token is required for this API",
                )
        except UnauthorizedError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"error": {"code": exc.code, "message": exc.message}},
            )
        return await call_next(request)

    @application.exception_handler(BiAgentError)
    async def handle_bi_agent_error(
        _request: Request,
        exc: BiAgentError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message}},
        )

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @application.post("/api/v1/auth/login", response_model=AuthSession)
    def login(
        payload: LoginRequest,
        runtime: Runtime = Depends(_runtime),
    ) -> AuthSession:
        return runtime.auth_service.login(payload)

    @application.get("/api/v1/auth/me", response_model=Principal)
    def current_principal(
        principal: Principal = Depends(_principal),
    ) -> Principal:
        return principal

    @application.get("/api/v1/admin/users", response_model=list[UserAccount])
    def list_users(
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> list[UserAccount]:
        _require_admin(principal)
        return runtime.auth_service.list_users(principal.tenant_id)

    @application.post(
        "/api/v1/semantic/models",
        response_model=SemanticModelVersion,
    )
    def publish_model(
        definition: SemanticModelDefinition,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> SemanticModelVersion:
        model = runtime.semantic_catalog.publish_model(
            definition,
            published_by=principal.user_id,
        )
        runtime.lineage_service.record_semantic_model(model)
        return model

    @application.get(
        "/api/v1/semantic/models",
        response_model=list[SemanticModelVersion],
    )
    def list_models(
        runtime: Runtime = Depends(_runtime),
    ) -> list[SemanticModelVersion]:
        return runtime.semantic_catalog.list_models()

    @application.get(
        "/api/v1/semantic/models/{model_id}",
        response_model=SemanticModelVersion,
    )
    def get_model(
        model_id: str,
        version: int | None = Query(default=None, ge=1),
        runtime: Runtime = Depends(_runtime),
    ) -> SemanticModelVersion:
        return runtime.semantic_catalog.get_model(model_id, version)

    @application.post("/api/v1/metrics", response_model=MetricDraft)
    def create_metric(
        payload: MetricCreateRequest,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> MetricDraft:
        _require_data_admin(principal)
        if payload.created_by is None:
            payload = payload.model_copy(update={"created_by": principal.user_id})
        return runtime.semantic_catalog.create_metric(payload)

    @application.patch(
        "/api/v1/metrics/{metric_id}/draft",
        response_model=MetricDraft,
    )
    def update_metric_draft(
        metric_id: str,
        payload: MetricDraftUpdate,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> MetricDraft:
        _require_data_admin(principal)
        return runtime.semantic_catalog.update_metric_draft(metric_id, payload)

    @application.post(
        "/api/v1/metrics/{metric_id}/publish",
        response_model=MetricVersion,
    )
    def publish_metric(
        metric_id: str,
        payload: MetricPublishRequest,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> MetricVersion:
        _require_data_admin(principal)
        if payload.published_by is None:
            payload = payload.model_copy(update={"published_by": principal.user_id})
        metric = runtime.semantic_catalog.publish_metric(metric_id, payload)
        runtime.lineage_service.record_metric(metric)
        return metric

    @application.get("/api/v1/metrics", response_model=list[MetricVersion])
    def list_metrics(
        model_id: str | None = Query(default=None),
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> list[MetricVersion]:
        metrics = runtime.semantic_catalog.list_metrics(model_id=model_id)
        if principal.is_data_admin:
            return metrics
        decisions = runtime.governance_service.check_access(
            principal,
            [
                AccessRequirement(
                    resource_type=PolicyResourceType.METRIC,
                    resource_id=item.metric_id,
                    parent_model_id=item.definition.model_id,
                    capability=AccessCapability.DISCOVER,
                )
                for item in metrics
            ],
        )
        allowed = {item.requirement.resource_id for item in decisions if item.allowed}
        return [item for item in metrics if item.metric_id in allowed]

    @application.get(
        "/api/v1/metrics/{metric_id}/draft",
        response_model=MetricDraft,
    )
    def get_metric_draft(
        metric_id: str,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> MetricDraft:
        _require_data_admin(principal)
        return runtime.semantic_catalog.get_metric_draft(metric_id)

    @application.get(
        "/api/v1/metrics/{metric_id}",
        response_model=MetricVersion,
    )
    def get_metric(
        metric_id: str,
        version: int | None = Query(default=None, ge=1),
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> MetricVersion:
        metric = runtime.semantic_catalog.get_metric(metric_id, version)
        decision = runtime.governance_service.check_access(
            principal,
            [
                AccessRequirement(
                    resource_type=PolicyResourceType.METRIC,
                    resource_id=metric_id,
                    parent_model_id=metric.definition.model_id,
                    capability=AccessCapability.DISCOVER,
                )
            ],
        )[0]
        if not decision.allowed:
            raise BiAgentError(
                "metric_discovery_denied",
                f"Metric {metric_id} is not visible to the current user",
                status_code=403,
            )
        return metric

    @application.post("/api/v1/semantic/query", response_model=ResultSet)
    def semantic_query(
        spec: QuerySpec,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> ResultSet:
        return runtime.query_service.execute(
            spec,
            requested_by=principal.user_id,
            principal=principal,
        )

    @application.get(
        "/api/v1/query-runs/{query_run_id}",
        response_model=QueryRun,
    )
    def get_query_run(
        query_run_id: str,
        runtime: Runtime = Depends(_runtime),
    ) -> QueryRun:
        return runtime.query_run_store.get(query_run_id)

    @application.get(
        "/api/v1/catalog/datasources",
        response_model=list[DataSource],
    )
    def list_data_sources(
        runtime: Runtime = Depends(_runtime),
    ) -> list[DataSource]:
        return runtime.catalog_service.list_data_sources()

    @application.post(
        "/api/v1/catalog/datasources/{data_source_id}/sync",
        response_model=CatalogSnapshot,
    )
    def sync_catalog(
        data_source_id: str,
        runtime: Runtime = Depends(_runtime),
    ) -> CatalogSnapshot:
        source = runtime.catalog_service.get_data_source(data_source_id)
        snapshot = runtime.catalog_service.sync(data_source_id)
        runtime.lineage_service.record_catalog_snapshot(source, snapshot)
        return snapshot

    @application.get(
        "/api/v1/catalog/datasources/{data_source_id}/snapshot",
        response_model=CatalogSnapshot,
    )
    def get_catalog_snapshot(
        data_source_id: str,
        version: int | None = Query(default=None, ge=1),
        runtime: Runtime = Depends(_runtime),
    ) -> CatalogSnapshot:
        return runtime.catalog_service.get_snapshot(data_source_id, version)

    @application.post(
        "/api/v1/warehouse/models",
        response_model=TransformationModel,
    )
    def create_transformation(
        payload: TransformationModelCreateRequest,
        runtime: Runtime = Depends(_runtime),
    ) -> TransformationModel:
        model = runtime.warehouse_service.create_model(payload)
        runtime.lineage_service.record_transformation(model)
        return model

    @application.get(
        "/api/v1/warehouse/models",
        response_model=list[TransformationModel],
    )
    def list_transformations(
        runtime: Runtime = Depends(_runtime),
    ) -> list[TransformationModel]:
        return runtime.warehouse_service.list_models()

    @application.post(
        "/api/v1/warehouse/models/{transformation_id}/run",
        response_model=MaterializationRun,
    )
    def run_transformation(
        transformation_id: str,
        runtime: Runtime = Depends(_runtime),
    ) -> MaterializationRun:
        return runtime.warehouse_service.run(transformation_id)

    @application.get(
        "/api/v1/warehouse/runs",
        response_model=list[MaterializationRun],
    )
    def list_materializations(
        transformation_id: str | None = Query(default=None),
        runtime: Runtime = Depends(_runtime),
    ) -> list[MaterializationRun]:
        return runtime.warehouse_service.list_runs(transformation_id)

    @application.post(
        "/api/v1/governance/resource-policies",
        response_model=ResourcePolicy,
    )
    def create_resource_policy(
        payload: ResourcePolicyCreateRequest,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> ResourcePolicy:
        _require_data_admin(principal)
        return runtime.governance_service.create_resource_policy(payload)

    @application.get(
        "/api/v1/governance/resource-policies",
        response_model=list[ResourcePolicy],
    )
    def list_resource_policies(
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> list[ResourcePolicy]:
        _require_data_admin(principal)
        return runtime.governance_service.list_resource_policies()

    @application.post(
        "/api/v1/governance/row-policies",
        response_model=RowPolicy,
    )
    def create_row_policy(
        payload: RowPolicyCreateRequest,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> RowPolicy:
        _require_data_admin(principal)
        return runtime.governance_service.create_row_policy(payload)

    @application.get(
        "/api/v1/governance/row-policies",
        response_model=list[RowPolicy],
    )
    def list_row_policies(
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> list[RowPolicy]:
        _require_data_admin(principal)
        return runtime.governance_service.list_row_policies()

    @application.post(
        "/api/v1/governance/groups",
        response_model=AccessGroup,
    )
    def create_access_group(
        payload: AccessGroupCreateRequest,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> AccessGroup:
        _require_data_admin(principal)
        return runtime.governance_service.create_group(
            payload,
            tenant_id=principal.tenant_id,
        )

    @application.get(
        "/api/v1/governance/groups",
        response_model=list[AccessGroup],
    )
    def list_access_groups(
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> list[AccessGroup]:
        _require_data_admin(principal)
        return runtime.governance_service.list_groups(
            tenant_id=principal.tenant_id,
        )

    @application.post(
        "/api/v1/governance/groups/{group_id}/members",
        response_model=AccessGroupMember,
    )
    def add_access_group_member(
        group_id: str,
        payload: AccessGroupMemberCreateRequest,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> AccessGroupMember:
        _require_data_admin(principal)
        return runtime.governance_service.add_group_member(
            group_id,
            payload,
            tenant_id=principal.tenant_id,
        )

    @application.get(
        "/api/v1/governance/groups/{group_id}/members",
        response_model=list[AccessGroupMember],
    )
    def list_access_group_members(
        group_id: str,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> list[AccessGroupMember]:
        _require_data_admin(principal)
        return runtime.governance_service.list_group_members(
            group_id,
            tenant_id=principal.tenant_id,
        )

    @application.post(
        "/api/v1/governance/access-grants",
        response_model=DataAccessGrant,
    )
    def create_data_access_grant(
        payload: DataAccessGrantCreateRequest,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> DataAccessGrant:
        _require_data_admin(principal)
        return runtime.governance_service.create_access_grant(
            payload,
            tenant_id=principal.tenant_id,
            created_by=principal.user_id,
        )

    @application.get(
        "/api/v1/governance/access-grants",
        response_model=list[DataAccessGrant],
    )
    def list_data_access_grants(
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> list[DataAccessGrant]:
        _require_data_admin(principal)
        return runtime.governance_service.list_access_grants(
            tenant_id=principal.tenant_id,
        )

    @application.delete(
        "/api/v1/governance/access-grants/{grant_id}",
        status_code=204,
    )
    def revoke_data_access_grant(
        grant_id: str,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> Response:
        _require_data_admin(principal)
        runtime.governance_service.revoke_access_grant(
            grant_id,
            tenant_id=principal.tenant_id,
        )
        return Response(status_code=204)

    @application.get(
        "/api/v1/governance/me",
        response_model=EffectiveAccessSummary,
    )
    def get_effective_access(
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> EffectiveAccessSummary:
        return runtime.governance_service.effective_access(principal)

    @application.get("/api/v1/admin/settings/llm", response_model=LlmSettings)
    def get_llm_settings(
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> LlmSettings:
        _require_admin(principal)
        return runtime.platform_settings_service.get_llm("platform")

    @application.put("/api/v1/admin/settings/llm", response_model=LlmSettings)
    def update_llm_settings(
        payload: LlmSettingsUpdateRequest,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> LlmSettings:
        _require_admin(principal)
        return runtime.platform_settings_service.update_llm(
            "platform",
            payload,
            updated_by=principal.user_id,
        )

    @application.get(
        "/api/v1/admin/settings/embedding",
        response_model=EmbeddingSettings,
    )
    def get_embedding_settings(
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> EmbeddingSettings:
        _require_admin(principal)
        return runtime.platform_settings_service.get_embedding(
            "platform",
            fallback=_embedding_settings_fallback(runtime),
        )

    @application.put(
        "/api/v1/admin/settings/embedding",
        response_model=EmbeddingSettings,
    )
    def update_embedding_settings(
        payload: EmbeddingSettingsUpdateRequest,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> EmbeddingSettings:
        _require_admin(principal)
        return runtime.platform_settings_service.update_embedding(
            "platform",
            payload,
            updated_by=principal.user_id,
            fallback=_embedding_settings_fallback(runtime),
        )

    @application.get("/api/v1/lineage/graph", response_model=LineageGraph)
    def get_lineage(
        node_id: str | None = Query(default=None),
        depth: int = Query(default=3, ge=0, le=10),
        runtime: Runtime = Depends(_runtime),
    ) -> LineageGraph:
        return runtime.lineage_service.graph(node_id=node_id, depth=depth)

    @application.post(
        "/api/v1/knowledge/documents",
        response_model=KnowledgeDocument,
    )
    def create_knowledge_document(
        payload: KnowledgeDocumentCreateRequest,
        runtime: Runtime = Depends(_runtime),
    ) -> KnowledgeDocument:
        return runtime.knowledge_service.create_document(payload)

    @application.get(
        "/api/v1/knowledge/documents",
        response_model=list[KnowledgeDocument],
    )
    def list_knowledge_documents(
        runtime: Runtime = Depends(_runtime),
    ) -> list[KnowledgeDocument]:
        return runtime.knowledge_service.list_documents()

    @application.post("/api/v1/knowledge/ask", response_model=KnowledgeAnswer)
    def ask_knowledge(
        payload: KnowledgeQuestion,
        runtime: Runtime = Depends(_runtime),
    ) -> KnowledgeAnswer:
        return runtime.knowledge_service.ask(payload)

    @application.post("/api/v1/analysis/compare")
    def compare_metric(
        payload: ComparisonRequest,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> dict[str, object]:
        result = runtime.analysis_service.compare(payload, principal=principal)
        return result.model_dump(mode="json")

    @application.post("/api/v1/reports", response_model=ReportDocument)
    def generate_report(
        payload: ReportGenerateRequest,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> ReportDocument:
        report = runtime.report_service.generate(
            payload,
            owner=principal.user_id,
            principal=principal,
        )
        runtime.lineage_service.record_report(report)
        return report

    @application.get("/api/v1/reports", response_model=list[ReportDocument])
    def list_reports(
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> list[ReportDocument]:
        return runtime.report_service.list(owner=principal.user_id)

    @application.get("/api/v1/reports/{report_id}", response_model=ReportDocument)
    def get_report(
        report_id: str,
        runtime: Runtime = Depends(_runtime),
    ) -> ReportDocument:
        return runtime.report_service.get(report_id)

    @application.post(
        "/api/v1/workspace/views",
        response_model=SavedView,
    )
    def save_workspace_view(
        payload: SaveViewRequest,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> SavedView:
        metric_versions = []
        save_request = payload
        if payload.query_run_id is not None:
            run = runtime.query_run_store.get(payload.query_run_id)
            if run.compiled_query is not None:
                metric_versions = run.compiled_query.applied_metric_versions
                versions = {item.metric_id: item.version for item in metric_versions}
                pinned_metrics = [
                    metric.model_copy(
                        update={
                            "version": versions.get(metric.metric_id, metric.version)
                        }
                    )
                    for metric in payload.query_spec.metrics
                ]
                save_request = payload.model_copy(
                    update={
                        "query_spec": payload.query_spec.model_copy(
                            update={"metrics": pinned_metrics}
                        )
                    }
                )
        view = runtime.saved_view_service.save(
            save_request,
            owner=principal.user_id,
            metric_versions=metric_versions,
        )
        runtime.lineage_service.record_saved_view(view)
        return view

    @application.get(
        "/api/v1/workspace/views",
        response_model=list[SavedView],
    )
    def list_workspace_views(
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> list[SavedView]:
        return runtime.saved_view_service.list(owner=principal.user_id)

    @application.get(
        "/api/v1/workspace/views/{view_id}",
        response_model=SavedView,
    )
    def get_workspace_view(
        view_id: str,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> SavedView:
        view = runtime.saved_view_service.get(view_id)
        if not principal.is_admin and view.owner != principal.user_id:
            requirements = runtime.governance_service.requirements_for_query(
                view.query_spec
            )
            decisions = runtime.governance_service.check_access(
                principal,
                requirements,
            )
            if any(not item.allowed for item in decisions):
                raise BiAgentError(
                    "workspace_view_access_denied",
                    "This view requires data permissions the current user does not "
                    "have",
                    status_code=403,
                )
        return view

    @application.post(
        "/api/v1/dashboards",
        response_model=DashboardDraft,
    )
    def create_dashboard(
        payload: DashboardCreateRequest,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> DashboardDraft:
        _validate_dashboard_widgets(payload.widgets, runtime, principal)
        return runtime.dashboard_service.create(
            payload,
            owner=principal.user_id,
            tenant_id=principal.tenant_id,
        )

    @application.post(
        "/api/v1/dashboards/{dashboard_id}/publish",
        response_model=DashboardVersion,
    )
    def publish_dashboard(
        dashboard_id: str,
        payload: DashboardPublishRequest,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> DashboardVersion:
        draft = runtime.dashboard_service.get_draft(
            dashboard_id,
            tenant_id=principal.tenant_id,
        )
        _require_dashboard_editor(
            draft,
            principal,
        )
        _validate_dashboard_widgets(
            draft.widgets,
            runtime,
            principal,
        )
        if payload.published_by is None:
            payload = payload.model_copy(update={"published_by": principal.user_id})
        dashboard = runtime.dashboard_service.publish(dashboard_id, payload)
        runtime.lineage_service.record_dashboard(dashboard)
        return dashboard

    @application.get(
        "/api/v1/dashboards",
        response_model=list[DashboardVersion],
    )
    def list_dashboards(
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> list[DashboardVersion]:
        summaries = runtime.custom_dashboard_service.list_for(principal)
        details = [
            runtime.custom_dashboard_service.get_for(
                item.dashboard_id,
                principal,
            )
            for item in summaries
        ]
        return [_visible_dashboard_version(item) for item in details]

    @application.patch(
        "/api/v1/dashboards/{dashboard_id}/draft",
        response_model=DashboardDraft,
    )
    def update_dashboard_draft(
        dashboard_id: str,
        payload: DashboardDraftUpdate,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> DashboardDraft:
        _require_dashboard_editor(
            runtime.dashboard_service.get_draft(
                dashboard_id,
                tenant_id=principal.tenant_id,
            ),
            principal,
        )
        if payload.widgets is not None:
            _validate_dashboard_widgets(payload.widgets, runtime, principal)
        return runtime.dashboard_service.update_draft(dashboard_id, payload)

    @application.get(
        "/api/v1/dashboards/{dashboard_id}/draft",
        response_model=DashboardDraft,
    )
    def get_dashboard_draft(
        dashboard_id: str,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> DashboardDraft:
        _require_dashboard_editor(
            runtime.dashboard_service.get_draft(
                dashboard_id,
                tenant_id=principal.tenant_id,
            ),
            principal,
        )
        return runtime.dashboard_service.get_draft(
            dashboard_id,
            tenant_id=principal.tenant_id,
        )

    @application.get(
        "/api/v1/dashboards/{dashboard_id}",
        response_model=DashboardVersion,
    )
    def get_dashboard(
        dashboard_id: str,
        version: int | None = Query(default=None, ge=1),
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> DashboardVersion:
        detail = runtime.custom_dashboard_service.get_for(
            dashboard_id,
            principal,
            version=version,
        )
        return _visible_dashboard_version(detail)

    @application.get(
        "/api/v1/custom-dashboards",
        response_model=list[CustomDashboardSummary],
    )
    def list_custom_dashboards(
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> list[CustomDashboardSummary]:
        return runtime.custom_dashboard_service.list_for(principal)

    @application.get(
        "/api/v1/personal-dashboard/settings",
        response_model=PersonalDashboardSettings,
    )
    def get_personal_dashboard_settings(
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> PersonalDashboardSettings:
        return runtime.personal_dashboard_settings_service.get(
            tenant_id=principal.tenant_id,
            user_id=principal.user_id,
        )

    @application.put(
        "/api/v1/personal-dashboard/settings",
        response_model=PersonalDashboardSettings,
    )
    def update_personal_dashboard_settings(
        payload: PersonalDashboardSettingsUpdate,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> PersonalDashboardSettings:
        accessible_dashboard_ids = {
            dashboard.dashboard_id
            for dashboard in runtime.custom_dashboard_service.list_for(principal)
        }
        available_robot_ids = {
            robot.robot_id
            for robot in runtime.robot_service.list()
            if robot.definition.enabled
        }
        return runtime.personal_dashboard_settings_service.update(
            PersonalDashboardSettingsUpdate(
                dashboard_ids=[
                    item
                    for item in payload.dashboard_ids
                    if item in accessible_dashboard_ids
                ],
                robot_ids=[
                    item for item in payload.robot_ids if item in available_robot_ids
                ],
            ),
            tenant_id=principal.tenant_id,
            user_id=principal.user_id,
        )

    @application.get(
        "/api/v1/custom-dashboards/{dashboard_id}",
        response_model=CustomDashboardDetail,
    )
    def get_custom_dashboard(
        dashboard_id: str,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> CustomDashboardDetail:
        return runtime.custom_dashboard_service.get_for(
            dashboard_id,
            principal,
        )

    @application.delete(
        "/api/v1/custom-dashboards/{dashboard_id}",
        status_code=204,
    )
    def delete_custom_dashboard(
        dashboard_id: str,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> Response:
        runtime.custom_dashboard_service.delete_for(dashboard_id, principal)
        runtime.lineage_service.delete_dashboard(dashboard_id)
        runtime.personal_dashboard_settings_service.remove_dashboard(
            dashboard_id,
            tenant_id=principal.tenant_id,
        )
        return Response(status_code=204)

    @application.post(
        "/api/v1/products",
        response_model=DataProductVersion,
    )
    def create_product(
        payload: DataProductCreateRequest,
        runtime: Runtime = Depends(_runtime),
    ) -> DataProductVersion:
        return runtime.product_service.create(payload)

    @application.post(
        "/api/v1/products/{product_id}/publish",
        response_model=DataProductVersion,
    )
    def publish_product(
        product_id: str,
        payload: DataProductPublishRequest,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> DataProductVersion:
        if payload.published_by is None:
            payload = payload.model_copy(update={"published_by": principal.user_id})
        product = runtime.product_service.publish(product_id, payload)
        runtime.lineage_service.record_data_product(product)
        return product

    @application.get(
        "/api/v1/products",
        response_model=list[DataProductVersion],
    )
    def list_products(
        runtime: Runtime = Depends(_runtime),
    ) -> list[DataProductVersion]:
        return runtime.product_service.list_latest()

    @application.get(
        "/api/v1/products/{product_id}",
        response_model=DataProductVersion,
    )
    def get_product(
        product_id: str,
        version: int | None = Query(default=None, ge=1),
        runtime: Runtime = Depends(_runtime),
    ) -> DataProductVersion:
        return runtime.product_service.get(product_id, version)

    @application.post("/api/v1/robots", response_model=Robot)
    def create_robot(
        payload: RobotCreateRequest,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> Robot:
        robot = runtime.robot_service.create(payload, owner=principal.user_id)
        runtime.lineage_service.record_robot(robot)
        return robot

    @application.get("/api/v1/robots", response_model=list[Robot])
    def list_robots(
        available: bool = Query(default=False),
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> list[Robot]:
        if available:
            return [
                robot
                for robot in runtime.robot_service.list()
                if robot.definition.enabled and robot.definition.visible_on_dashboard
            ]
        return runtime.robot_service.list(owner=principal.user_id)

    @application.post("/api/v1/robots/run-due", response_model=list[RobotRun])
    def run_due_robots(
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> list[RobotRun]:
        _require_admin(principal)
        return runtime.robot_service.run_due(runtime.robot_runtime.execute)

    @application.get(
        "/api/v1/robots/{robot_id}/runs",
        response_model=list[RobotRun],
    )
    def list_robot_runs(
        robot_id: str,
        runtime: Runtime = Depends(_runtime),
    ) -> list[RobotRun]:
        return runtime.robot_service.list_runs(robot_id)

    @application.post(
        "/api/v1/robots/{robot_id}/run",
        response_model=RobotRun,
    )
    def run_robot(
        robot_id: str,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> RobotRun:
        return runtime.robot_service.run(
            robot_id,
            runtime.robot_runtime.execute,
            principal=principal,
        )

    @application.get("/api/v1/robots/{robot_id}", response_model=Robot)
    def get_robot(
        robot_id: str,
        runtime: Runtime = Depends(_runtime),
    ) -> Robot:
        return runtime.robot_service.get(robot_id)

    @application.post("/api/v1/chat/turns")
    def chat_turn(
        payload: ChatRequest,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> StreamingResponse:
        service: ChatService = runtime.chat_service
        availability = service.get_availability()
        if not availability.available:
            raise BiAgentError(
                "llm_not_configured",
                availability.message,
                status_code=503,
            )
        return StreamingResponse(
            service.stream(
                payload,
                owner=principal.user_id,
                principal=principal,
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    @application.post(
        "/api/v1/chat/turns/{turn_id}/save-analysis",
        response_model=Robot,
    )
    def save_chat_analysis(
        turn_id: str,
        payload: ChatAnalysisSaveRequest | None = None,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> Robot:
        publish_to_dashboard = (
            payload.publish_to_dashboard if payload is not None else True
        )
        turn = runtime.chat_service.get_turn(turn_id, owner=principal.user_id)
        existing = next(
            (
                robot
                for robot in runtime.robot_service.list(owner=principal.user_id)
                if robot.definition.source_turn_id == turn_id
            ),
            None,
        )
        if existing is None:
            definition = _robot_definition_from_turn(
                turn,
                publish_to_dashboard=publish_to_dashboard,
            )
            existing = runtime.robot_service.create(
                RobotCreateRequest(definition=definition),
                owner=principal.user_id,
            )
            runtime.lineage_service.record_robot(existing)
        elif existing.definition.visible_on_dashboard != publish_to_dashboard:
            existing = runtime.robot_service.set_dashboard_visibility(
                existing.robot_id,
                publish_to_dashboard,
            )
        settings = runtime.personal_dashboard_settings_service.get(
            tenant_id=principal.tenant_id,
            user_id=principal.user_id,
        )
        if settings.configured:
            robot_ids = list(settings.robot_ids)
            if publish_to_dashboard and existing.robot_id not in robot_ids:
                robot_ids.append(existing.robot_id)
            elif not publish_to_dashboard:
                robot_ids = [item for item in robot_ids if item != existing.robot_id]
            if robot_ids != settings.robot_ids:
                runtime.personal_dashboard_settings_service.update(
                    PersonalDashboardSettingsUpdate(
                        dashboard_ids=settings.dashboard_ids,
                        robot_ids=robot_ids,
                    ),
                    tenant_id=principal.tenant_id,
                    user_id=principal.user_id,
                )
        return existing

    @application.get(
        "/api/v1/chat/availability",
        response_model=ChatAvailability,
    )
    def chat_availability(
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> ChatAvailability:
        return runtime.chat_service.get_availability()

    @application.get(
        "/api/v1/conversations",
        response_model=list[ConversationSummary],
    )
    def list_conversations(
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> list[ConversationSummary]:
        return runtime.chat_service.list_conversations(owner=principal.user_id)

    @application.get(
        "/api/v1/conversations/{conversation_id}",
        response_model=Conversation,
    )
    def get_conversation(
        conversation_id: str,
        runtime: Runtime = Depends(_runtime),
        principal: Principal = Depends(_principal),
    ) -> Conversation:
        return runtime.chat_service.get_conversation(
            conversation_id,
            owner=principal.user_id,
        )

    return application


def _robot_definition_from_turn(
    turn: ChatTurn,
    *,
    publish_to_dashboard: bool,
) -> RobotDefinition:
    question = " ".join(turn.user_text.split())
    name = question[:120]
    if turn.query_spec is not None:
        capability = RobotCapability.QUERY
    elif turn.comparison_request is not None and any(
        isinstance(block, ReportBlock) for block in turn.blocks
    ):
        capability = RobotCapability.REPORT
    elif turn.comparison_request is not None and any(
        isinstance(block, AnalysisBlock) for block in turn.blocks
    ):
        capability = RobotCapability.ANALYSIS
    else:
        raise BiAgentError(
            "analysis_mapping_required",
            "当前回答没有可保存的受控 SQL 映射。",
            status_code=422,
        )
    description = f"保存自数据 Agent 对话，包含 {len(turn.sql_snapshots)} 条 SQL 快照"
    return RobotDefinition(
        name=name,
        description=description,
        question=turn.user_text,
        source_turn_id=turn.turn_id,
        capability=capability,
        instruction=turn.user_text,
        query_spec=turn.query_spec,
        comparison_request=turn.comparison_request,
        sql_snapshots=turn.sql_snapshots,
        visible_on_dashboard=publish_to_dashboard,
        enabled=True,
    )


def _runtime(request: Request) -> Runtime:
    runtime: Runtime = request.app.state.runtime
    return runtime


def _principal(
    request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
    x_role: str | None = Header(default=None, alias="X-Role"),
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-Id"),
) -> Principal:
    authenticated = getattr(request.state, "authenticated_principal", None)
    if isinstance(authenticated, Principal):
        return authenticated
    if authorization is not None:
        scheme, separator, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not separator or not token.strip():
            raise UnauthorizedError(
                "invalid_authorization",
                "Authorization header must use the Bearer scheme",
            )
        return _runtime(request).auth_service.authenticate(token.strip())
    settings = _runtime(request).settings
    if settings.require_auth:
        raise UnauthorizedError(
            "authentication_required",
            "A bearer token is required for this API",
        )
    roles = [item.strip() for item in (x_role or "analyst").split(",") if item.strip()]
    return Principal(
        tenant_id=x_tenant_id or "default",
        user_id=x_user_id or "demo@bi-agent.local",
        roles=roles or ["analyst"],
    )


def _require_admin(principal: Principal) -> None:
    if not principal.is_admin:
        raise BiAgentError(
            "admin_required",
            "This operation requires the admin role",
            status_code=403,
        )


def _embedding_settings_fallback(runtime: Runtime) -> EmbeddingSettings:
    settings = runtime.settings
    return EmbeddingSettings(
        tenant_id="platform",
        endpoint=settings.embedding_base_url or OPENROUTER_BASE_URL,
        model=settings.embedding_model,
        revision=settings.embedding_revision,
        dimension=settings.embedding_dimension,
        timeout_seconds=settings.embedding_timeout_seconds,
        batch_size=settings.embedding_batch_size,
        max_concurrency=settings.embedding_max_concurrency,
        enabled=True,
    )


def _require_data_admin(principal: Principal) -> None:
    if not ({"admin", "data_steward"} & set(principal.roles)):
        raise BiAgentError(
            "data_admin_required",
            "This operation requires the admin or data_steward role",
            status_code=403,
        )


def _require_dashboard_editor(
    dashboard: DashboardDraft,
    principal: Principal,
) -> None:
    if not (principal.is_admin or dashboard.owner == principal.user_id):
        raise BiAgentError(
            "dashboard_edit_denied",
            "Only the dashboard owner can edit this custom dashboard",
            status_code=403,
        )


def _validate_dashboard_widgets(
    widgets: Sequence[DashboardWidget],
    runtime: Runtime,
    principal: Principal,
) -> None:
    for widget in widgets:
        if widget.view_id is None:
            if widget.query_spec is None:
                raise BiAgentError(
                    "dashboard_widget_invalid",
                    "An inline dashboard widget requires a QuerySpec",
                    status_code=422,
                )
            runtime.query_service.validate(widget.query_spec, principal)
            continue
        view = runtime.saved_view_service.get(widget.view_id)
        if not principal.is_admin and view.owner != principal.user_id:
            raise BiAgentError(
                "dashboard_view_access_denied",
                "A custom dashboard can only use the owner's saved views",
                status_code=403,
            )


def _visible_dashboard_version(
    detail: CustomDashboardDetail,
) -> DashboardVersion:
    return detail.dashboard.model_copy(
        update={"widgets": [item.widget for item in detail.widgets if item.allowed]}
    )


def _is_public_path(path: str) -> bool:
    return (
        path == "/health"
        or path == "/api/v1/auth/login"
        or path in {"/docs", "/redoc", "/openapi.json"}
    )
