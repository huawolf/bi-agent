"""Projection of authoritative semantic assets into rebuildable retrieval documents."""

from __future__ import annotations

from bi_contracts import (
    RetrievalDocument,
    RetrieverEntityType,
    SemanticModelVersion,
)

from bi_semantic.catalog import SemanticCatalog


class SemanticEntityProjector:
    """Create index input from published models, metrics, dimensions, and relations."""

    def __init__(
        self,
        catalog: SemanticCatalog,
        *,
        tenant_id: str = "default",
        index_version: str = "unversioned",
    ) -> None:
        self._catalog = catalog
        self._tenant_id = tenant_id
        self._index_version = index_version

    def project(self) -> list[RetrievalDocument]:
        documents: list[RetrievalDocument] = []
        models = self._catalog.list_models()
        for model in models:
            documents.extend(self._project_model(model))
        for metric in self._catalog.list_metrics():
            definition = metric.definition
            model = self._catalog.get_model(definition.model_id)
            documents.append(
                RetrievalDocument(
                    tenant_id=self._tenant_id,
                    entity_type=RetrieverEntityType.METRIC,
                    entity_id=metric.metric_id,
                    version=metric.version,
                    display_name=definition.display_name or definition.name,
                    canonical_name=definition.name,
                    english_name=definition.english_name,
                    aliases=definition.synonyms,
                    description=definition.description,
                    domain=definition.domain,
                    business_line=definition.business_line,
                    semantic_model=definition.model_id,
                    tags=[
                        *definition.tags,
                        definition.metric_type.value,
                        *(item for item in (definition.tier,) if item),
                    ],
                    access_scope=definition.sensitivity,
                    metadata={
                        "model_id": definition.model_id,
                        "model_version": model.version,
                        "metric_type": definition.metric_type.value,
                        "aggregation": (
                            definition.aggregation.value
                            if definition.aggregation is not None
                            else None
                        ),
                        "formula": definition.formula_description,
                        "unit": definition.unit,
                        "currency": definition.currency,
                        "supported_dimensions": definition.supported_dimensions,
                        "excluded_dimensions": definition.excluded_dimensions,
                        "codes": [f"metric:{metric.metric_id}@v{metric.version}"],
                    },
                    index_version=self._index_version,
                )
            )
        return documents

    def _project_model(self, model: SemanticModelVersion) -> list[RetrievalDocument]:
        definition = model.definition
        documents = [
            RetrievalDocument(
                tenant_id=self._tenant_id,
                entity_type=RetrieverEntityType.SEMANTIC_MODEL,
                entity_id=definition.model_id,
                version=model.version,
                display_name=definition.name,
                canonical_name=definition.model_id,
                aliases=[definition.dataset_name],
                description=definition.description,
                domain=definition.dataset_name,
                semantic_model=definition.model_id,
                tags=[definition.dataset_name],
                metadata={
                    "model_id": definition.model_id,
                    "dataset_name": definition.dataset_name,
                    "table_name": definition.table_name,
                    "timezone": definition.timezone,
                    "default_time_dimension": definition.default_time_dimension,
                    "codes": [f"model:{definition.model_id}@v{model.version}"],
                },
                index_version=self._index_version,
            )
        ]
        for dimension in definition.dimensions:
            documents.append(
                RetrievalDocument(
                    tenant_id=self._tenant_id,
                    entity_type=RetrieverEntityType.DIMENSION,
                    entity_id=f"{definition.model_id}:{dimension.resource_id}",
                    version=model.version,
                    display_name=dimension.description or dimension.name,
                    canonical_name=dimension.name,
                    aliases=[dimension.name, *dimension.synonyms],
                    description=dimension.description,
                    domain=definition.dataset_name,
                    semantic_model=definition.model_id,
                    metadata={
                        "model_id": definition.model_id,
                        "dimension_id": dimension.resource_id,
                        "dimension_name": dimension.name,
                        "data_type": dimension.data_type.value,
                        "codes": [f"dimension:{dimension.resource_id}"],
                    },
                    index_version=self._index_version,
                )
            )
            for member in dimension.values:
                documents.append(
                    RetrievalDocument(
                        tenant_id=self._tenant_id,
                        entity_type=RetrieverEntityType.DIMENSION_VALUE,
                        entity_id=(
                            f"{definition.model_id}:{dimension.resource_id}:"
                            f"{member.value}"
                        ),
                        version=model.version,
                        display_name=member.display_name or member.value,
                        canonical_name=member.value,
                        aliases=member.aliases,
                        description=f"{dimension.description or dimension.name}成员："
                        f"{member.display_name or member.value}",
                        domain=definition.dataset_name,
                        semantic_model=definition.model_id,
                        dimension_path=(
                            member.hierarchy_path
                            or [dimension.description or dimension.name, member.value]
                        ),
                        metadata={
                            "model_id": definition.model_id,
                            "dimension_id": dimension.resource_id,
                            "dimension_name": dimension.name,
                            "normalized_value": member.value,
                            "hierarchy_path": member.hierarchy_path,
                            "codes": [
                                f"dimension_value:{definition.model_id}:"
                                f"{dimension.resource_id}:{member.value}"
                            ],
                        },
                        index_version=self._index_version,
                    )
                )
        return documents
