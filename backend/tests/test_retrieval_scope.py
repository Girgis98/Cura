from __future__ import annotations

import pytest
from app.rag.retrieval import _scoped_statement, lexical_retrieve
from app.rag.types import RetrievalScope


class _EmptyResult:
    def all(self) -> list[object]:
        return []


class _CapturingSession:
    statement: object | None = None
    parameters: dict[str, object] | None = None

    def execute(self, statement: object, parameters: dict[str, object]) -> _EmptyResult:
        self.statement = statement
        self.parameters = parameters
        return _EmptyResult()


def test_retrieval_scope_defaults_to_unrestricted_knowledge_base() -> None:
    scope = RetrievalScope()

    assert scope.collections is None
    assert scope.knowledge_base_ids is None
    assert scope.languages is None
    assert scope.access_policies is None
    assert scope.document_versions is None
    assert scope.denies_all is False


def test_explicit_empty_allow_list_fails_closed() -> None:
    statement, parameters = _scoped_statement(
        "SELECT 1 WHERE TRUE /* retrieval_scope */",
        RetrievalScope(collections=frozenset()),
    )

    assert "AND FALSE" in str(statement)
    assert parameters == {}


def test_scope_values_are_normalised_and_bounded() -> None:
    scope = RetrievalScope(
        knowledge_base_ids=frozenset({" kb-1 ", "kb-1"}),
        collections=frozenset({" patient-faq ", "patient-faq"}),
        languages=frozenset({"en"}),
        access_policies=frozenset({"patient"}),
        document_versions=frozenset({1, 2}),
    )

    assert scope.collections == frozenset({"patient-faq"})
    assert scope.knowledge_base_ids == frozenset({"kb-1"})
    assert scope.languages == frozenset({"en"})
    assert scope.access_policies == frozenset({"patient"})
    assert scope.document_versions == frozenset({1, 2})
    with pytest.raises(ValueError, match="positive integers"):
        RetrievalScope(document_versions=frozenset({0}))
    with pytest.raises(ValueError, match="must not be blank"):
        RetrievalScope(collections=frozenset({"  "}))


def test_scope_filters_use_bound_parameters_not_interpolated_values() -> None:
    untrusted_collection = "patient' OR 1=1 --"
    session = _CapturingSession()

    result = lexical_retrieve(
        session,  # type: ignore[arg-type]
        "metoprolol",
        scope=RetrievalScope(collections=frozenset({untrusted_collection})),
    )

    assert result == []
    assert session.statement is not None
    assert session.parameters is not None
    assert untrusted_collection not in str(session.statement)
    assert "scope_collections" in str(session.statement)
    assert session.parameters["scope_collections"] == (untrusted_collection,)
