"""What a route needs, declared with one decorator placed under ``@router.get(...)``.

* ``@public``: no credentials needed (health, the sign-in screens, hooks that verify themselves).
* ``@authenticated``: any signed-in caller, whatever their role.
* ``@requires("a", "b")``: the user needs ALL of these permission codes.
* ``@requires_any("a", "b")``: the user needs AT LEAST ONE of them.
* ``@trusted_service``: a trusted internal service acting for no user (any such service).
* ``@trusted_service_for("a", "b")``: a trusted internal service acting for no user, and only the
  ones named (the service's own name for the credential it presented).

Each decorator sets one attribute on the function and returns it unchanged, so its order against
``@router.get(...)`` does not matter. A second declaration on the same function, and an empty or
blank permission code, are refused when the module is imported.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal, TypeVar

DECLARATION_ATTR = "__authz_declaration__"

Kind = Literal["public", "authenticated", "all", "any", "trusted_service"]

F = TypeVar("F", bound=Callable[..., Any])  # a decorator keeps the function's own signature


@dataclass(frozen=True)
class Declaration:
    kind: Kind
    codes: tuple[str, ...] = ()
    # Only for ``trusted_service``: the services allowed to call. Empty means any trusted service.
    callers: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.callers:
            if self.kind != "trusted_service":
                raise ValueError(f"{self.kind!r} takes no callers")
            if not all(isinstance(c, str) and c.strip() for c in self.callers):
                raise ValueError("a caller name must be a non-empty string")
        # A declaration that cannot be built open: ``all`` with no codes would pass everyone.
        if self.kind in ("all", "any"):
            if not self.codes or not all(isinstance(c, str) and c.strip() for c in self.codes):
                raise ValueError(f"{self.kind!r} needs at least one non-empty permission code")
        elif self.kind in ("public", "authenticated", "trusted_service"):
            if self.codes:
                raise ValueError(f"{self.kind!r} takes no permission codes")
        else:
            raise ValueError(f"unknown declaration kind {self.kind!r}")


def declaration_of(endpoint: Any) -> Declaration | None:
    """The declaration of a route's endpoint, or None when it declared nothing."""
    found = getattr(endpoint, DECLARATION_ATTR, None)
    return found if isinstance(found, Declaration) else None


def _declare(fn: F, declaration: Declaration) -> F:
    if declaration_of(fn) is not None:
        raise ValueError(f"{getattr(fn, '__name__', fn)!r} is already declared")
    setattr(fn, DECLARATION_ATTR, declaration)
    return fn


def _codes(codes: Sequence[str]) -> tuple[str, ...]:
    if not codes or not all(isinstance(c, str) and c.strip() for c in codes):
        # An empty list would let every signed-in user through.
        raise ValueError("a permission declaration needs at least one non-empty code")
    return tuple(codes)


def public(fn: F) -> F:
    return _declare(fn, Declaration("public"))


def authenticated(fn: F) -> F:
    return _declare(fn, Declaration("authenticated"))


def trusted_service(fn: F) -> F:
    return _declare(fn, Declaration("trusted_service"))


def trusted_service_for(*callers: str) -> Callable[[F], F]:
    """A trusted service route that only the named services may call. At least one name: an empty
    list would read as "any service", the opposite of naming them."""
    if not callers or not all(isinstance(c, str) and c.strip() for c in callers):
        raise ValueError("trusted_service_for needs at least one non-empty service name")
    declaration = Declaration("trusted_service", callers=tuple(callers))
    return lambda fn: _declare(fn, declaration)


def requires(*codes: str) -> Callable[[F], F]:
    declaration = Declaration("all", _codes(codes))
    return lambda fn: _declare(fn, declaration)


def requires_any(*codes: str) -> Callable[[F], F]:
    declaration = Declaration("any", _codes(codes))
    return lambda fn: _declare(fn, declaration)
