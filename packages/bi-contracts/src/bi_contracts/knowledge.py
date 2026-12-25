"""Business knowledge and citation contracts."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class KnowledgeDocumentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=256)
    content: str = Field(min_length=1)
    domain: str = "general"
    tags: list[str] = Field(default_factory=list)
    source_ref: str | None = None
    version: str = "1"


class KnowledgeDocument(KnowledgeDocumentCreateRequest):
    document_id: str
    created_at: datetime
    updated_at: datetime


class KnowledgeQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=4000)
    domain: str | None = None
    top_k: int = Field(default=3, ge=1, le=10)


class KnowledgeCitation(BaseModel):
    document_id: str
    chunk_id: str
    title: str
    snippet: str
    source_ref: str | None = None
    score: float = Field(ge=0)


class KnowledgeAnswer(BaseModel):
    question: str
    answer: str
    citations: list[KnowledgeCitation] = Field(default_factory=list)
    matched_terms: list[str] = Field(default_factory=list)
