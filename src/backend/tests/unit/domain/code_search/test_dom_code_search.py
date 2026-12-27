"""Smoke test for AnvilGit domain `code_search`."""

from __future__ import annotations

from anvilgit_base.code_search import SUBMODULES
from anvilgit_base.code_search.lexer.spec import run_code_search_lexer_spec


def test_code_search_submodules_and_spec() -> None:
    assert "lexer" in SUBMODULES
    res = run_code_search_lexer_spec({"repo": "core-forge"})
    assert res["module"] == "code_search.lexer.spec"
    assert res["input_keys"] == ["repo"]
