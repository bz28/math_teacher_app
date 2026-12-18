"""Every enum in an LLM output schema must match its declared type.

The API rejects `{"type": ["string", "null"], "enum": [..., None]}` with a
400 ("Enum value ... does not match declared type"), which took down AI
grading on tagged homework in prod on Dec 18. Use anyOf for a nullable enum.
"""
from typing import Any

from api.core import llm_schemas
from api.core.grading_methods import AI_GRADING_METHODS_SCHEMA

_PY = {"string": str, "null": type(None), "integer": int, "number": (int, float), "boolean": bool}


def _bad_enums(node: Any, path: str = "$") -> list[str]:
    bad: list[str] = []
    if isinstance(node, dict):
        t, enum = node.get("type"), node.get("enum")
        if enum is not None and isinstance(t, list):
            bad.append(f"{path}: enum with a type union {t}")
        elif enum is not None and isinstance(t, str) and t in _PY:
            bad += [f"{path}: {v!r} is not {t}" for v in enum if not isinstance(v, _PY[t])]
        for k, v in node.items():
            bad += _bad_enums(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            bad += _bad_enums(v, f"{path}[{i}]")
    return bad


def test_grading_methods_schema_has_no_mismatched_enum() -> None:
    assert _bad_enums(AI_GRADING_METHODS_SCHEMA) == []


def test_all_llm_schemas_have_no_mismatched_enum() -> None:
    schemas = {k: v for k, v in vars(llm_schemas).items() if k.isupper() and isinstance(v, dict)}
    bad = {k: b for k, v in schemas.items() if (b := _bad_enums(v))}
    assert bad == {}
