"""Chinese-aware, tenant-isolated text analysis for retrieval."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

_IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
_MEANINGFUL = re.compile(r"[\w\u4e00-\u9fff]+", re.UNICODE)

_SHARED_STOPWORDS = (
    "的",
    "了",
    "和",
    "与",
    "及",
    "在",
    "是",
    "有",
    "一些",
    "请问",
    "请",
    "我想",
    "看一下",
    "查看",
)
_ANALYSIS_STOPWORDS = (
    "分析",
    "情况",
    "表现",
    "数据",
    "多少",
    "怎么样",
    "什么",
)


class TextAnalyzer(Protocol):
    """Stable text analysis contract used for both indexing and querying."""

    version: str

    def analyze(self, text: str) -> list[str]: ...


@dataclass(frozen=True)
class StopwordLayer:
    """A versioned stopword set owned by a platform or tenant boundary."""

    name: str
    version: str
    words: frozenset[str]

    @property
    def digest(self) -> str:
        payload = "\n".join(sorted(self.words)).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()[:16]


@dataclass(frozen=True)
class LayeredStopwords:
    """Shared, analysis-scenario, and tenant/business stopword layers."""

    shared: StopwordLayer = StopwordLayer(
        "shared",
        "1",
        frozenset(_SHARED_STOPWORDS),
    )
    analysis: StopwordLayer = StopwordLayer(
        "analysis",
        "1",
        frozenset(_ANALYSIS_STOPWORDS),
    )
    tenant: StopwordLayer = StopwordLayer("tenant", "1", frozenset())

    @property
    def words(self) -> frozenset[str]:
        return self.shared.words | self.analysis.words | self.tenant.words

    @property
    def version(self) -> str:
        return f"{self.shared.version}:{self.analysis.version}:{self.tenant.version}"

    @property
    def digest(self) -> str:
        payload = "|".join(
            (
                self.shared.digest,
                self.analysis.digest,
                self.tenant.digest,
            )
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def normalize_text(text: str) -> str:
    """Apply conservative width, case, and whitespace normalization."""

    normalized = unicodedata.normalize("NFKC", text).lower()
    return " ".join(normalized.split())


class JiebaTextAnalyzer:
    """Use an isolated jieba tokenizer with protected business vocabulary."""

    def __init__(
        self,
        *,
        user_dict: Iterable[str] = (),
        stopwords: LayeredStopwords | None = None,
        version_prefix: str = "jieba-search-v1",
    ) -> None:
        import jieba  # type: ignore[import-untyped]

        self._jieba = jieba
        jieba.setLogLevel(30)
        self._tokenizer = jieba.Tokenizer()
        self.stopwords = stopwords or LayeredStopwords()
        self._protected = frozenset(
            normalize_text(word).strip()
            for word in user_dict
            if normalize_text(word).strip()
        )
        for word in sorted(self._protected):
            self._tokenizer.add_word(word)
            self._tokenizer.add_word(word.lower())
        dictionary_digest = hashlib.sha256(
            "\n".join(sorted(self._protected)).encode("utf-8")
        ).hexdigest()[:16]
        self.version = (
            f"{version_prefix}:jieba:{jieba.__version__}:dict:{dictionary_digest}:"
            f"stop:{self.stopwords.version}:{self.stopwords.digest}"
        )

    def analyze(self, text: str) -> list[str]:
        normalized = normalize_text(text)
        if not normalized:
            return []
        tokens: list[str] = []
        cursor = 0
        for match in _IDENTIFIER.finditer(normalized):
            tokens.extend(self._tokenize_segment(normalized[cursor : match.start()]))
            tokens.append(match.group(0))
            cursor = match.end()
        tokens.extend(self._tokenize_segment(normalized[cursor:]))
        return [
            token
            for token in tokens
            if token and (token in self._protected or token not in self.stopwords.words)
        ]

    def _tokenize_segment(self, segment: str) -> list[str]:
        if not segment.strip():
            return []
        return [
            token.strip().lower()
            for token in self._tokenizer.cut_for_search(segment)
            if token.strip()
            and _MEANINGFUL.fullmatch(token.strip())
            and not token.strip().isspace()
        ]
