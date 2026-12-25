"""Viewer-aware custom dashboard manifests computed in one authorization batch."""

from typing import Protocol

from bi_contracts import (
    AccessCapability,
    AccessDecision,
    AccessRequirement,
    AccessSubjectType,
    BiAgentError,
    CustomDashboardDetail,
    CustomDashboardSummary,
    DashboardAudience,
    DashboardVersion,
    DashboardVisibility,
    DashboardWidget,
    DashboardWidgetAccess,
    EffectiveAccessSummary,
    NotFoundError,
    PolicyResourceType,
    Principal,
    QuerySpec,
    SavedView,
)

from bi_visual.dashboard import DashboardService
from bi_visual.service import SavedViewService


class AccessController(Protocol):
    def check_access(
        self,
        principal: Principal,
        requirements: list[AccessRequirement],
    ) -> list[AccessDecision]: ...

    def requirements_for_query(self, spec: QuerySpec) -> list[AccessRequirement]: ...

    def effective_access(self, principal: Principal) -> EffectiveAccessSummary: ...


class CustomDashboardService:
    """Build custom dashboard views without leaking unauthorized query specs."""

    def __init__(
        self,
        dashboard_service: DashboardService,
        saved_view_service: SavedViewService,
        access_controller: AccessController,
    ) -> None:
        self._dashboards = dashboard_service
        self._views = saved_view_service
        self._access = access_controller

    def list_for(self, principal: Principal) -> list[CustomDashboardSummary]:
        dashboards = self._dashboards.list_latest(tenant_id=principal.tenant_id)
        group_ids = set(self._access.effective_access(principal).group_ids)
        candidates = [
            dashboard
            for dashboard in dashboards
            if self._is_audience_visible(dashboard, principal, group_ids)
        ]
        details = self._build_details(candidates, principal)
        summaries: list[CustomDashboardSummary] = []
        for detail in details:
            dashboard = detail.dashboard
            accessible = sum(item.allowed for item in detail.widgets)
            is_owner = self._can_manage(dashboard, principal)
            explicit_share = (
                dashboard.owner != principal.user_id
                and dashboard.visibility is DashboardVisibility.RESTRICTED
            )
            if not is_owner and not explicit_share and accessible == 0:
                continue
            summaries.append(
                CustomDashboardSummary(
                    dashboard_id=dashboard.dashboard_id,
                    name=dashboard.name,
                    description=dashboard.description,
                    folder=dashboard.folder,
                    owner=dashboard.owner,
                    visibility=dashboard.visibility,
                    version=dashboard.version,
                    accessible_widget_count=accessible,
                    total_widget_count=len(detail.widgets),
                    can_edit=is_owner,
                    published_at=dashboard.published_at,
                )
            )
        return summaries

    def get_for(
        self,
        dashboard_id: str,
        principal: Principal,
        version: int | None = None,
    ) -> CustomDashboardDetail:
        dashboard = self._dashboards.get(dashboard_id, version)
        if self._dashboards.tenant_for(dashboard_id) != principal.tenant_id:
            raise BiAgentError(
                "dashboard_access_denied",
                "This custom dashboard belongs to another tenant",
                status_code=403,
            )
        group_ids = set(self._access.effective_access(principal).group_ids)
        if not self._is_audience_visible(dashboard, principal, group_ids):
            raise BiAgentError(
                "dashboard_access_denied",
                "This custom dashboard is not shared with the current user",
                status_code=403,
            )
        return self._build_details([dashboard], principal)[0]

    def _build_details(
        self,
        dashboards: list[DashboardVersion],
        principal: Principal,
    ) -> list[CustomDashboardDetail]:
        view_index: dict[str, SavedView | None] = {}
        all_requirements: list[AccessRequirement] = []
        dashboard_views: dict[str, list[SavedView | None]] = {}
        for dashboard in dashboards:
            items: list[SavedView | None] = []
            for widget in dashboard.widgets:
                if widget.view_id not in view_index:
                    try:
                        view_index[widget.view_id] = self._views.get(widget.view_id)
                    except NotFoundError:
                        view_index[widget.view_id] = None
                view = view_index[widget.view_id]
                items.append(view)
                if view is not None:
                    all_requirements.extend(
                        self._access.requirements_for_query(view.query_spec)
                    )
            dashboard_views[dashboard.dashboard_id] = items

        decisions = self._access.check_access(principal, all_requirements)
        decision_index = {
            (
                item.requirement.resource_type,
                item.requirement.resource_id,
                item.requirement.capability,
            ): item
            for item in decisions
        }

        result: list[CustomDashboardDetail] = []
        for dashboard in dashboards:
            widget_access: list[DashboardWidgetAccess] = []
            for widget, view in zip(
                dashboard.widgets,
                dashboard_views[dashboard.dashboard_id],
                strict=True,
            ):
                widget_access.append(self._widget_access(widget, view, decision_index))
            result.append(
                CustomDashboardDetail(
                    dashboard=dashboard,
                    widgets=widget_access,
                    can_edit=self._can_manage(dashboard, principal),
                )
            )
        return result

    def _widget_access(
        self,
        widget: DashboardWidget,
        view: SavedView | None,
        decision_index: dict[
            tuple[PolicyResourceType, str, AccessCapability],
            AccessDecision,
        ],
    ) -> DashboardWidgetAccess:
        if view is None:
            return DashboardWidgetAccess(
                widget=widget,
                allowed=False,
            )
        requirements = self._access.requirements_for_query(view.query_spec)
        denied = [
            requirement
            for requirement in requirements
            if not decision_index[
                (
                    requirement.resource_type,
                    requirement.resource_id,
                    requirement.capability,
                )
            ].allowed
        ]
        allowed = not denied
        return DashboardWidgetAccess(
            widget=widget,
            allowed=allowed,
            view_name=view.name if allowed else None,
            query_spec=view.query_spec if allowed else None,
            chart_spec=view.chart_spec if allowed else None,
            required_resources=requirements,
            denied_resources=denied,
        )

    def _is_audience_visible(
        self,
        dashboard: DashboardVersion,
        principal: Principal,
        group_ids: set[str],
    ) -> bool:
        if principal.is_admin or dashboard.owner == principal.user_id:
            return True
        if dashboard.visibility is DashboardVisibility.TENANT:
            return True
        if dashboard.visibility is DashboardVisibility.PRIVATE:
            return False
        return any(
            self._audience_matches(item, principal.user_id, group_ids)
            for item in dashboard.audiences
        )

    @staticmethod
    def _audience_matches(
        audience: DashboardAudience,
        user_id: str,
        group_ids: set[str],
    ) -> bool:
        return (
            audience.subject_type == AccessSubjectType.USER.value
            and audience.subject_id == user_id
            or audience.subject_type == AccessSubjectType.GROUP.value
            and audience.subject_id in group_ids
        )

    @staticmethod
    def _can_manage(dashboard: DashboardVersion, principal: Principal) -> bool:
        return principal.is_admin or dashboard.owner == principal.user_id
