from pathlib import Path

from bi_contracts import KnowledgeDocumentCreateRequest, KnowledgeQuestion
from bi_knowledge import KnowledgeService
from sqlalchemy import create_engine


def test_hybrid_search_returns_citations(tmp_path: Path) -> None:
    service = KnowledgeService(create_engine(f"sqlite:///{tmp_path / 'control.db'}"))
    service.create_document(
        KnowledgeDocumentCreateRequest(
            title="净收入口径",
            content="净收入等于支付金额减去退款金额，金额单位为人民币元。",
            domain="commerce",
            source_ref="metric:net_revenue",
        )
    )
    answer = service.ask(KnowledgeQuestion(question="净收入怎么算？", top_k=2))

    assert "支付金额减去退款金额" in answer.answer
    assert answer.citations
    assert answer.citations[0].source_ref == "metric:net_revenue"


def test_replace_document_reindexes_content(tmp_path: Path) -> None:
    service = KnowledgeService(create_engine(f"sqlite:///{tmp_path / 'control.db'}"))
    created = service.create_document(
        KnowledgeDocumentCreateRequest(
            title="维度说明",
            content="销售渠道包括线上和门店。",
            domain="commerce",
            version="1",
        )
    )

    replaced = service.replace_document(
        created.document_id,
        KnowledgeDocumentCreateRequest(
            title="维度说明",
            content="销售渠道包括线上、门店和分销。",
            domain="commerce",
            version="2",
        ),
    )
    answer = service.ask(KnowledgeQuestion(question="分销渠道是什么", top_k=1))

    assert replaced.version == "2"
    assert "分销" in answer.answer
    assert answer.citations[0].document_id == created.document_id
