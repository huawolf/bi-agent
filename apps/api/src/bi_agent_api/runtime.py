"""Composition root for domain services used by API and workers."""

from dataclasses import dataclass

from bi_agent import (
    ChatService,
    DeterministicQuestionPlanner,
    QuestionPlanner,
    RobotRuntime,
)
from bi_analysis import AnalysisService, ReportService
from bi_catalog import CatalogService, WarehouseService
from bi_contracts import (
    ConflictError,
    DashboardCreateRequest,
    DashboardPublishRequest,
    DashboardVisibility,
    DashboardWidget,
    DataProductCreateRequest,
    DataProductDefinition,
    DataProductPublishRequest,
    DataProductStatus,
    KnowledgeDocumentCreateRequest,
    LineageEdge,
    LineageEvidenceType,
    LineageNode,
    LineageNodeType,
    PolicyEffect,
    PolicyResourceType,
    Principal,
    ResourcePolicyCreateRequest,
    ResourceReference,
    RobotCapability,
    RobotCreateRequest,
    RobotDefinition,
    SavedView,
    SaveViewRequest,
)
from bi_governance import GovernanceService
from bi_knowledge import KnowledgeService
from bi_lineage import LineageService
from bi_platform import AuthService, LlmConnection, PlatformSettingsService
from bi_products import DataProductService, RobotService
from bi_query import DuckDBExecutor, QueryService
from bi_query.storage import QueryRunStore
from bi_semantic import SemanticCatalog, SemanticCompiler
from bi_visual import (
    ChartBuilder,
    CustomDashboardService,
    DashboardService,
    SavedViewService,
)
from sqlalchemy import Engine, create_engine

from bi_agent_api.demo import ensure_demo_catalog, ensure_demo_database
from bi_agent_api.planner_runtime import ConfiguredQuestionPlanner
from bi_agent_api.settings import Settings


@dataclass
class Runtime:
    settings: Settings
    engine: Engine
    catalog_service: CatalogService
    semantic_catalog: SemanticCatalog
    warehouse_service: WarehouseService
    governance_service: GovernanceService
    auth_service: AuthService
    platform_settings_service: PlatformSettingsService
    lineage_service: LineageService
    query_service: QueryService
    query_run_store: QueryRunStore
    saved_view_service: SavedViewService
    dashboard_service: DashboardService
    custom_dashboard_service: CustomDashboardService
    knowledge_service: KnowledgeService
    analysis_service: AnalysisService
    report_service: ReportService
    product_service: DataProductService
    robot_service: RobotService
    robot_runtime: RobotRuntime
    chat_service: ChatService

    def close(self) -> None:
        self.engine.dispose()


def build_runtime(
    settings: Settings,
    planner: QuestionPlanner | None = None,
) -> Runtime:
    _ensure_sqlite_parent(settings.control_database_url)
    engine = create_engine(settings.control_database_url)
    demo_planner = DeterministicQuestionPlanner()

    catalog_service = CatalogService(engine)
    semantic_catalog = SemanticCatalog(engine)
    warehouse_service = WarehouseService(engine)
    auth_service = AuthService(
        engine,
        token_secret=settings.auth_secret,
        token_ttl_seconds=settings.auth_token_ttl_seconds,
    )
    platform_settings_service = PlatformSettingsService(
        engine,
        secret=settings.platform_secret or settings.auth_secret,
    )
    governance_service = GovernanceService(
        engine,
        dimension_resolver=semantic_catalog.resolve_dimension_id,
    )
    lineage_service = LineageService(engine)
    saved_view_service = SavedViewService(engine)
    dashboard_service = DashboardService(engine)
    custom_dashboard_service = CustomDashboardService(
        dashboard_service,
        saved_view_service,
        governance_service,
    )
    knowledge_service = KnowledgeService(engine)
    product_service = DataProductService(engine)
    robot_service = RobotService(engine)

    if settings.bootstrap_demo:
        ensure_demo_database(settings.duckdb_path)
        catalog_service.register_duckdb(
            "commerce",
            "电商演示库",
            settings.duckdb_path,
        )
        catalog_service.sync("commerce")
        ensure_demo_catalog(semantic_catalog)

    compiler = SemanticCompiler(semantic_catalog, dialect="duckdb")
    executor = DuckDBExecutor(settings.duckdb_path)
    query_run_store = QueryRunStore(engine)
    query_service = QueryService(
        compiler=compiler,
        executor=executor,
        store=query_run_store,
        source_snapshot=f"duckdb:{settings.duckdb_path.name}",
        policy_controller=governance_service,
    )
    analysis_service = AnalysisService(query_service, semantic_catalog)
    report_service = ReportService(engine, analysis_service)
    chart_builder = ChartBuilder()
    bootstrap_connection = None
    if settings.llm_base_url and settings.llm_model:
        bootstrap_connection = LlmConnection(
            endpoint=settings.llm_base_url,
            model=settings.llm_model,
            api_key=settings.llm_api_key,
            timeout_seconds=settings.llm_timeout_seconds,
        )
    chat_planner: QuestionPlanner = planner or ConfiguredQuestionPlanner(
        semantic_catalog=semantic_catalog,
        settings_service=platform_settings_service,
        fallback=demo_planner,
        bootstrap_connection=bootstrap_connection,
        tenant_id="platform",
    )
    chat_service = ChatService(
        engine=engine,
        semantic_catalog=semantic_catalog,
        query_service=query_service,
        saved_views=saved_view_service,
        planner=chat_planner,
        chart_builder=chart_builder,
        knowledge_service=knowledge_service,
        analysis_service=analysis_service,
        report_service=report_service,
        on_view_saved=lineage_service.record_saved_view,
    )
    robot_runtime = RobotRuntime(
        chat_service=chat_service,
        analysis_service=analysis_service,
        report_service=report_service,
        knowledge_service=knowledge_service,
    )

    if settings.bootstrap_demo:
        _seed_auth(auth_service, settings.demo_password)
        _seed_governance(governance_service, semantic_catalog)
        _seed_lineage(
            lineage_service,
            catalog_service,
            semantic_catalog,
        )
        _seed_knowledge(knowledge_service)
        demo_view = _seed_workspace_and_dashboard(
            planner=demo_planner,
            query_service=query_service,
            saved_view_service=saved_view_service,
            dashboard_service=dashboard_service,
            lineage_service=lineage_service,
            chart_builder=chart_builder,
        )
        _seed_products_and_robots(
            planner=demo_planner,
            product_service=product_service,
            robot_service=robot_service,
            lineage_service=lineage_service,
            dashboard_id=("commerce_overview" if demo_view is not None else None),
        )

    return Runtime(
        settings=settings,
        engine=engine,
        catalog_service=catalog_service,
        semantic_catalog=semantic_catalog,
        warehouse_service=warehouse_service,
        governance_service=governance_service,
        auth_service=auth_service,
        platform_settings_service=platform_settings_service,
        lineage_service=lineage_service,
        query_service=query_service,
        query_run_store=query_run_store,
        saved_view_service=saved_view_service,
        dashboard_service=dashboard_service,
        custom_dashboard_service=custom_dashboard_service,
        knowledge_service=knowledge_service,
        analysis_service=analysis_service,
        report_service=report_service,
        product_service=product_service,
        robot_service=robot_service,
        robot_runtime=robot_runtime,
        chat_service=chat_service,
    )


def _seed_auth(auth_service: AuthService, demo_password: str) -> None:
    try:
        auth_service.create_user(
            user_id="portal@bi-agent.local",
            password=demo_password,
            roles=["admin", "analyst"],
            display_name="分析门户演示管理员",
        )
    except ConflictError:
        return


def _seed_governance(
    service: GovernanceService,
    semantic_catalog: SemanticCatalog,
) -> None:
    existing = {
        (policy.resource_type, policy.resource_id, policy.role)
        for policy in service.list_resource_policies()
    }
    model = semantic_catalog.get_model("commerce")
    for resource_type, resource_id in [
        (PolicyResourceType.SEMANTIC_MODEL, "commerce"),
        *(
            (PolicyResourceType.METRIC, metric.metric_id)
            for metric in semantic_catalog.list_metrics(model_id="commerce")
        ),
        *(
            (PolicyResourceType.DIMENSION, dimension.resource_id)
            for dimension in model.definition.dimensions
        ),
    ]:
        for role in ("admin", "analyst", "operator"):
            if (resource_type, resource_id, role) in existing:
                continue
            service.create_resource_policy(
                ResourcePolicyCreateRequest(
                    name=f"Demo access {resource_type.value}:{resource_id} for {role}",
                    resource_type=resource_type,
                    resource_id=resource_id,
                    role=role,
                    effect=PolicyEffect.ALLOW,
                )
            )


def _seed_lineage(
    lineage: LineageService,
    catalog: CatalogService,
    semantic_catalog: SemanticCatalog,
) -> None:
    source = catalog.get_data_source("commerce")
    lineage.upsert_node(
        LineageNode(
            node_id="datasource:commerce",
            node_type=LineageNodeType.DATASOURCE,
            name=source.name,
            metadata={"kind": source.kind.value},
        )
    )
    lineage.add_edge(
        LineageEdge(
            source_id="datasource:commerce",
            target_id="table:sales_fact",
            evidence_type=LineageEvidenceType.RUNTIME,
            evidence="catalog_snapshot:commerce",
        )
    )
    for model in semantic_catalog.list_models():
        lineage.record_semantic_model(model)
    for metric in semantic_catalog.list_metrics(model_id="commerce"):
        lineage.record_metric(metric)


def _seed_knowledge(service: KnowledgeService) -> None:
    existing = {document.title: document for document in service.list_documents()}
    documents = [
        KnowledgeDocumentCreateRequest(
            title="净收入指标口径",
            content=(
                "净收入等于支付金额减去退款金额。这里的支付金额对应有效订单的实收金额，"
                "仅统计状态为 completed 或 refunded 且 payment_status 为 paid 的订单，"
                "金额单位为人民币元。净收入是派生指标，依赖 paid_revenue 和 "
                "refund_amount 两个已发布原子指标。"
            ),
            domain="commerce",
            tags=["净收入", "指标口径"],
            source_ref="metric:net_revenue",
            version="3",
        ),
        KnowledgeDocumentCreateRequest(
            title="O2O 生鲜经营指标说明",
            content=(
                "示例数据覆盖 GMV、实收金额、退款金额、净收入、商品成本、毛利额、"
                "毛利率、客单价、综合优惠率、履约成本、贡献毛利、准时率、延迟率、"
                "取消率、退款率、复购率和客诉率。比率指标均由已发布原子指标通过公式派生，"
                "查询时必须经过语义编译和权限校验。"
            ),
            domain="commerce",
            tags=["GMV", "毛利率", "履约", "营销", "指标"],
            source_ref="model:commerce",
            version="3",
        ),
        KnowledgeDocumentCreateRequest(
            title="O2O 生鲜经营维度说明",
            content=(
                "销售渠道包括线上、门店、分销和第三方外卖。履约网络覆盖华东、华北、"
                "华南、华中、西南、西北和东北，并细分到北京、上海、深圳等城市以及前置仓、"
                "门店仓和中心仓。商品包含新鲜水果、时令蔬菜、肉禽蛋品、海鲜水产、"
                "乳品烘焙、酒水饮料、粮油调味和日用百货八个一级品类及 24 个二级品类。"
                "客户可按新客、普通会员、银卡、金卡、黑金以及家庭结构、获客渠道分析。"
                "营销和履约维度包括活动类型、优惠券类型、支付方式、配送时段、天气、"
                "节假日、履约状态和设备平台。"
            ),
            domain="commerce",
            tags=["渠道", "城市", "前置仓", "品类", "SKU", "客户分层", "履约"],
            source_ref="model:commerce",
            version="3",
        ),
        KnowledgeDocumentCreateRequest(
            title="合成 O2O 示例数据集说明",
            content=(
                "sales_fact 为订单商品明细粒度，每行代表一个订单中的一件 SKU。"
                "订单级指标使用 COUNT DISTINCT order_id 或 customer_id，数量和金额指标"
                "可按 order_id 去重后避免重复计算。数据为确定性合成数据，覆盖 2026 年"
                "全年、72 个 SKU、约 3000 个订单和 8000 余行明细，可用于权限、口径、"
                "时间趋势、维度下钻、异常和定制看板测试。"
            ),
            domain="commerce",
            tags=["数据集", "sales_fact", "测试"],
            source_ref="dataset:commerce",
            version="3",
        ),
    ]
    for document in documents:
        stored = existing.get(document.title)
        if stored is None:
            service.create_document(document)
        elif stored.version != document.version:
            service.replace_document(stored.document_id, document)


def _seed_workspace_and_dashboard(
    *,
    planner: DeterministicQuestionPlanner,
    query_service: QueryService,
    saved_view_service: SavedViewService,
    dashboard_service: DashboardService,
    lineage_service: LineageService,
    chart_builder: ChartBuilder,
) -> SavedView | None:
    if saved_view_service.list():
        return None
    principal = Principal(
        user_id="portal@bi-agent.local",
        roles=["analyst"],
    )
    seeds = [
        (
            "按渠道查看上周净收入",
            {"net_revenue": "净收入", "channel": "销售渠道"},
            "按销售渠道观察净收入贡献",
        ),
        (
            "按城市查看上周毛利率",
            {"gross_margin_rate": "毛利率", "city": "履约城市"},
            "比较不同城市的商品毛利表现",
        ),
        (
            "查看最近7天有效订单数趋势",
            {"paid_order_count": "有效订单数", "order_date": "日期"},
            "跟踪近期有效订单规模变化",
        ),
        (
            "按品类查看上周准时率",
            {"on_time_rate": "准时履约率", "product_category": "商品品类"},
            "识别履约体验较弱的商品品类",
        ),
    ]
    views: list[SavedView] = []
    for question, labels, description in seeds:
        spec = planner.plan(question)
        result = query_service.execute(
            spec,
            requested_by=principal.user_id,
            principal=principal,
        )
        chart = chart_builder.build(
            spec,
            result,
            metric_labels=labels,
        )
        view = saved_view_service.save(
            SaveViewRequest(
                name=chart.title,
                description=description,
                query_spec=spec,
                chart_spec=chart,
                query_run_id=result.query_run_id,
            ),
            owner=principal.user_id,
            metric_versions=result.metric_versions,
        )
        lineage_service.record_saved_view(view)
        views.append(view)
    dashboard = dashboard_service.create(
        DashboardCreateRequest(
            dashboard_id="commerce_overview",
            name="O2O 经营驾驶舱",
            description="覆盖收入、毛利、订单与履约体验的合成经营看板",
            visibility=DashboardVisibility.TENANT,
            widgets=[
                DashboardWidget(
                    view_id=view.view_id,
                    title=view.name,
                    column=(index % 2) * 6,
                    row=(index // 2) * 5,
                    width=6,
                    height=5,
                )
                for index, view in enumerate(views)
            ],
        ),
        owner=principal.user_id,
        tenant_id="default",
    )
    published = dashboard_service.publish(
        dashboard.dashboard_id,
        DashboardPublishRequest(published_by="demo"),
    )
    lineage_service.record_dashboard(published)
    return views[0]


def _seed_products_and_robots(
    *,
    planner: DeterministicQuestionPlanner,
    product_service: DataProductService,
    robot_service: RobotService,
    lineage_service: LineageService,
    dashboard_id: str | None,
) -> None:
    if robot_service.list():
        return
    query_spec = planner.plan("按渠道查看上周净收入")
    comparison = planner.plan_comparison("为什么上周净收入变化")
    robot_definitions = [
        (
            "weekly_revenue_query",
            RobotDefinition(
                name="周度净收入查询",
                description="按渠道获取上周净收入",
                capability=RobotCapability.QUERY,
                instruction="按渠道查看上周净收入",
                query_spec=query_spec,
            ),
        ),
        (
            "weekly_revenue_analysis",
            RobotDefinition(
                name="周度净收入归因",
                description="对比上周与上一周净收入变化",
                capability=RobotCapability.ANALYSIS,
                comparison_request=comparison,
            ),
        ),
        (
            "weekly_revenue_report",
            RobotDefinition(
                name="周度经营简报",
                description="生成净收入变化简报",
                capability=RobotCapability.REPORT,
                comparison_request=comparison,
            ),
        ),
    ]
    robot_ids: list[str] = []
    for robot_id, definition in robot_definitions:
        robot = robot_service.create(
            RobotCreateRequest(robot_id=robot_id, definition=definition),
            owner="portal@bi-agent.local",
        )
        lineage_service.record_robot(robot)
        robot_ids.append(robot.robot_id)

    if product_service.list_latest():
        return
    resource_references = [
        ResourceReference(resource_type="semantic_model", resource_id="commerce"),
        ResourceReference(resource_type="metric", resource_id="net_revenue"),
        *(
            ResourceReference(resource_type="robot", resource_id=item)
            for item in robot_ids
        ),
    ]
    if dashboard_id is not None:
        resource_references.append(
            ResourceReference(resource_type="dashboard", resource_id=dashboard_id)
        )
    draft = product_service.create(
        DataProductCreateRequest(
            product_id="commerce_analytics",
            definition=DataProductDefinition(
                name="O2O 生鲜经营分析产品",
                description="组合 O2O 语义模型、核心指标、履约看板和分析机器人",
                domain="commerce",
                owner="portal@bi-agent.local",
                resources=resource_references,
            ),
        )
    )
    if draft.status is DataProductStatus.DRAFT:
        product = product_service.publish(
            draft.product_id,
            DataProductPublishRequest(published_by="demo"),
        )
        lineage_service.record_data_product(product)


def _ensure_sqlite_parent(database_url: str) -> None:
    prefix = "sqlite:///"
    if not database_url.startswith(prefix):
        return
    database_path = database_url.removeprefix(prefix)
    if database_path == ":memory:":
        return
    from pathlib import Path

    Path(database_path).parent.mkdir(parents=True, exist_ok=True)
