"""Deterministic checks applied before a compiled query is executed."""

from bi_contracts import BiAgentError, CompiledQuery
from sqlglot import exp, parse
from sqlglot.errors import ParseError

_FORBIDDEN_NODES = (
    exp.Alter,
    exp.Command,
    exp.Create,
    exp.Delete,
    exp.Drop,
    exp.Insert,
    exp.Merge,
    exp.TruncateTable,
    exp.Update,
)


class SqlGuard:
    """Reject multi-statement, mutating, and over-limit queries."""

    def __init__(self, max_rows: int = 10000) -> None:
        self.max_rows = max_rows

    def validate(self, compiled: CompiledQuery, requested_limit: int) -> None:
        try:
            statements = parse(compiled.sql, read=compiled.dialect)
        except ParseError as exc:
            raise BiAgentError(
                "compiled_sql_invalid",
                "Compiled query SQL could not be parsed",
            ) from exc
        if len(statements) != 1:
            raise BiAgentError(
                "compiled_sql_multiple_statements",
                "Compiled query must contain exactly one statement",
            )
        statement = statements[0]
        if not isinstance(statement, (exp.Select, exp.Union)):
            raise BiAgentError(
                "read_only_query_required",
                "Only SELECT queries can be executed",
            )
        if any(statement.find(node_type) is not None for node_type in _FORBIDDEN_NODES):
            raise BiAgentError(
                "read_only_query_required",
                "Mutating statements are not allowed inside queries",
            )
        if requested_limit > self.max_rows:
            raise BiAgentError(
                "query_limit_exceeded",
                f"Query limit exceeds the maximum of {self.max_rows} rows",
            )
        limit = statement.args.get("limit")
        if limit is None:
            raise BiAgentError(
                "query_limit_required",
                "Compiled queries must include an explicit limit",
            )
        limit_expression = limit.expression
        if not isinstance(limit_expression, exp.Literal) or not limit_expression.is_int:
            raise BiAgentError(
                "query_limit_invalid",
                "Compiled query limit must be an integer literal",
            )
        if int(limit_expression.this) > requested_limit + 1:
            raise BiAgentError(
                "query_limit_exceeded",
                "Compiled query limit exceeds the requested limit",
            )
