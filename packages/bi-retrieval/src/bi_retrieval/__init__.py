"""Versioned Chinese semantic retrieval primitives."""

from bi_retrieval.embedding import (
    EmbeddingProvider,
    HashingEmbeddingProvider,
    OpenAICompatibleEmbeddingProvider,
    cosine_similarity,
)
from bi_retrieval.evaluation import (
    RetrievalEvalCase,
    RetrievalEvalResult,
    evaluate_retrieval,
)
from bi_retrieval.fusion import CandidateFuser, RRFConfig, RRFFusion
from bi_retrieval.index import (
    InMemoryRetrievalIndex,
    InMemoryVectorIndex,
    SQLiteRetrievalIndex,
    VectorIndex,
    VectorRecord,
)
from bi_retrieval.pipeline import RetrievalPipeline, RetrievalRuntime
from bi_retrieval.retrievers import (
    AliasExactRetriever,
    BM25Retriever,
    DimensionValueRetriever,
    Retriever,
    VectorRetriever,
    strip_analysis_intent,
)
from bi_retrieval.text import (
    JiebaTextAnalyzer,
    LayeredStopwords,
    StopwordLayer,
    TextAnalyzer,
    normalize_text,
)

__all__ = [
    "AliasExactRetriever",
    "BM25Retriever",
    "CandidateFuser",
    "DimensionValueRetriever",
    "EmbeddingProvider",
    "HashingEmbeddingProvider",
    "InMemoryRetrievalIndex",
    "InMemoryVectorIndex",
    "JiebaTextAnalyzer",
    "LayeredStopwords",
    "OpenAICompatibleEmbeddingProvider",
    "RRFConfig",
    "RRFFusion",
    "RetrievalEvalCase",
    "RetrievalEvalResult",
    "RetrievalPipeline",
    "RetrievalRuntime",
    "Retriever",
    "SQLiteRetrievalIndex",
    "StopwordLayer",
    "TextAnalyzer",
    "VectorRecord",
    "VectorIndex",
    "VectorRetriever",
    "cosine_similarity",
    "evaluate_retrieval",
    "normalize_text",
    "strip_analysis_intent",
]
