from __future__ import annotations

import pytest

from authz_core.declarations import (
    Declaration,
    authenticated,
    declaration_of,
    public,
    requires,
    requires_any,
    trusted_service,
)


def test_decorators_refuse_empty_codes_and_double_declaration() -> None:
    for decorator in (requires, requires_any):
        with pytest.raises(ValueError):
            decorator()
        with pytest.raises(ValueError):
            decorator("case.view", " ")
        with pytest.raises(ValueError):
            decorator("")

    def route() -> None: ...

    assert public(route) is route  # unchanged, only marked
    for second in (public, authenticated, trusted_service, requires("a.b"), requires_any("a.b")):
        with pytest.raises(ValueError, match="already declared"):
            second(route)
    assert declaration_of(route) == Declaration("public")


def test_declaration_of_reads_each_kind() -> None:
    def a() -> None: ...
    def b() -> None: ...
    def c() -> None: ...
    def d() -> None: ...
    def e() -> None: ...
    def f() -> None: ...

    assert declaration_of(public(a)) == Declaration("public")
    assert declaration_of(authenticated(b)) == Declaration("authenticated")
    assert declaration_of(requires("x.y", "x.z")(c)) == Declaration("all", ("x.y", "x.z"))
    assert declaration_of(requires_any("x.y")(d)) == Declaration("any", ("x.y",))
    assert declaration_of(trusted_service(e)) == Declaration("trusted_service")
    assert declaration_of(f) is None
    assert declaration_of(None) is None


def test_a_bad_declaration_cannot_be_built() -> None:
    bad: list[tuple[str, tuple[str, ...]]] = [
        ("bogus", ()),
        ("all", ()),
        ("any", ()),
        ("all", ("",)),
        ("any", ("a.b", "  ")),
        ("public", ("a.b",)),
        ("authenticated", ("a.b",)),
        ("trusted_service", ("a.b",)),
    ]
    for kind, codes in bad:
        with pytest.raises(ValueError):
            Declaration(kind, codes)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Declaration("all", (1,))  # type: ignore[arg-type]
