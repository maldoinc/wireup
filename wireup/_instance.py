from __future__ import annotations

import inspect
from typing import TYPE_CHECKING, Any, TypeVar

from wireup._annotations import injectable
from wireup.errors import WireupError
from wireup.util import stringify_type

if TYPE_CHECKING:
    from collections.abc import Callable

    from wireup.ioc.types import Qualifier

T = TypeVar("T")


def instance(
    obj: T,
    *,
    as_type: type[Any],
    qualifier: Qualifier | None = None,
) -> Callable[[], T]:
    """
    Register an existing instance with the container.

    :param obj: The instance to register.
    :param as_type: The type to expose to the container. Must be provided.
    :param qualifier: An optional qualifier for the instance.
    """

    @injectable(qualifier=qualifier, as_type=as_type)
    def _instance_provider() -> T:
        return obj

    _instance_provider.__annotations__["return"] = type(obj)
    _instance_provider.__signature__ = inspect.Signature(  # type: ignore[attr-defined]
        parameters=[],
        return_annotation=type(obj),
    )

    return _instance_provider


def provided_in_scope(
    klass: type[T],
    *,
    qualifier: Qualifier | None = None,
    error_message: str | None = None,
) -> Callable[[], T]:
    """
    Register an injectable type that will be provided upon entering a container scope.

    :param klass: The type to expose to the container. Must be provided.
    :param qualifier: An optional qualifier for the registration.
    If using a qualifier, use `wireup.qualified(T, qualifier=...)` for the provided value when entering a scope.
    :param error_message: An optional error message to raise when the value is not provided at scope entry.
    """

    @injectable(qualifier=qualifier, lifetime="scoped")
    def _injectable_provider() -> T:
        raise WireupError(error_message or f"{stringify_type(klass)} was not provided when entering the current scope.")

    _injectable_provider.__annotations__["return"] = klass
    _injectable_provider.__signature__ = inspect.Signature(  # type: ignore[attr-defined]
        parameters=[],
        return_annotation=klass,
    )

    return _injectable_provider
