from __future__ import annotations

import contextlib
import importlib
import warnings
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Any, TypeVar, overload

from typing_extensions import ParamSpec

from wireup.errors import WireupError
from wireup.ioc.types import (
    ConfigInjectionRequest,
    EmptyContainerInjectionRequest,
    InjectableLifetime,
    InjectableQualifier,
    InjectableType,
    Qualifier,
    TemplatedString,
)
from wireup.util import stringify_type

if TYPE_CHECKING:
    from collections.abc import Callable

_UNSET = object()


@overload
def Inject(*, config: str) -> InjectableType: ...


@overload
def Inject(*, param: str) -> InjectableType: ...


@overload
def Inject(*, expr: str) -> InjectableType: ...


@overload
def Inject(*, qualifier: Qualifier | None) -> InjectableType: ...


@overload
def Inject() -> InjectableType: ...


def Inject(  # noqa: N802
    *,
    config: str | None = None,
    param: str | None = None,
    expr: str | None = None,
    qualifier: Qualifier | object | None = _UNSET,
) -> InjectableType:
    """Let the Wireup container know how to inject this parameter.

    This function is used with `Annotated` to specify what should be injected.
    For example: `Annotated[str, Inject(config="env")]`.

    If used without arguments, it tells the container to inject the dependency based on the type hint.
    This is equivalent to `Injected[T]`.

    See the documentation for more details:
    https://maldoinc.github.io/wireup/latest/annotations/

    :param config: The configuration key to inject.
    :param param: Deprecated: Use `config` instead.
    :param expr: A templated string to inject.
        Variables in the format `${variable}` will be replaced with the value of the configuration key `variable`.
    :param qualifier: The qualifier to use when injecting a type that has multiple implementations.
    """
    provided = [name for name, value in (("config", config), ("param", param), ("expr", expr)) if value is not None]
    if qualifier is not _UNSET:
        provided.append("qualifier")

    if len(provided) > 1:
        msg = (
            f"Inject() arguments are mutually exclusive, but got: {', '.join(provided)}. "
            "Pass only one of 'config', 'param', 'expr', or 'qualifier'."
        )
        raise WireupError(msg)

    res: InjectableType
    if config is not None:
        res = ConfigInjectionRequest(config)
    elif param is not None:
        msg = f'Parameters have been renamed to Config. Use `Inject(config="{param}")` instead.'
        warnings.warn(msg, FutureWarning, stacklevel=2)
        res = ConfigInjectionRequest(param)
    elif expr is not None:
        res = ConfigInjectionRequest(TemplatedString(expr))
    elif qualifier is not _UNSET:
        res = InjectableQualifier(qualifier)
    else:
        res = EmptyContainerInjectionRequest()

    # Fastapi needs all dependencies to be wrapped with Depends.
    with contextlib.suppress(ModuleNotFoundError):

        def _inner() -> InjectableType:
            return res

        # This will act as a flag so that wireup knows this dependency belongs to it.
        _inner.__is_wireup_depends__ = True  # type: ignore[attr-defined]
        return importlib.import_module("fastapi").Depends(_inner)  # type: ignore[no-any-return]

    return res


P = ParamSpec("P")
T = TypeVar("T")

Injected = Annotated[T, Inject()]
"""Let the Wireup container know it must inject this parameter.

Alias of `Annotated[T, Inject()]`.
"""


@dataclass
class InjectableDeclaration:
    """Object containing injectable declaration metadata."""

    obj: Any
    qualifier: Qualifier | None = None
    lifetime: InjectableLifetime = "singleton"
    as_type: Any | None = None


@dataclass
class AbstractDeclaration:
    """Used to denote a registration for a injectable that is abstract."""

    obj: Any


def find_declaration(obj: Any) -> AbstractDeclaration | InjectableDeclaration | None:
    decl = getattr(obj, "__wireup_registration__", None)
    if decl is not None and decl.obj is obj:
        return decl  # type: ignore[no-any-return]
    return None


def get_declaration_or_raise(obj: Any) -> AbstractDeclaration | InjectableDeclaration:
    if decl := find_declaration(obj):
        return decl

    msg = f"Injectable {obj} is not decorated with @abstract or @injectable."
    raise WireupError(msg)


def _register_wireup_declaration(declaration: AbstractDeclaration | InjectableDeclaration) -> None:
    if find_declaration(declaration.obj) is not None:
        msg = (
            f"Cannot register {stringify_type(declaration.obj)} more than once. "
            "Stacking @injectable or @abstract decorators is not supported. "
            "Use a separate factory function for additional registrations."
        )
        raise WireupError(msg)
    declaration.obj.__wireup_registration__ = declaration


@overload
def injectable(
    obj: None = None,
    *,
    qualifier: Qualifier | None = None,
    lifetime: InjectableLifetime = "singleton",
    as_type: type[Any] | None = None,
) -> Callable[[T], T]:
    pass


@overload
def injectable(
    obj: T,
    *,
    qualifier: Qualifier | None = None,
    lifetime: InjectableLifetime = "singleton",
    as_type: type[Any] | None = None,
) -> T:
    pass


def injectable(
    obj: T | None = None,
    *,
    qualifier: Qualifier | None = None,
    lifetime: InjectableLifetime = "singleton",
    as_type: type[Any] | None = None,
) -> T | Callable[[T], T]:
    """Mark the decorated class or function as a Wireup injectable.

    This decorator registers the class or function with the Wireup container.
    Dependencies will be automatically injected based on type hints.

    See the documentation for more details:
    https://maldoinc.github.io/wireup/latest/injectables/

    :param qualifier: A unique identifier to distinguish between multiple implementations of the same type.
    :param lifetime: Controls the lifespan of the object (e.g. "singleton", "scoped", "transient").
        Default is "singleton".
    :param as_type: Register the injectable as a different type (e.g. a Protocol or ABC).
    """

    # Allow this to be used as a decorator factory or as a decorator directly.
    def _injectable_decorator(decorated_obj: T) -> T:
        _register_wireup_declaration(
            InjectableDeclaration(
                obj=decorated_obj,
                qualifier=qualifier,
                lifetime=lifetime,
                as_type=as_type,
            )
        )
        return decorated_obj

    return _injectable_decorator if obj is None else _injectable_decorator(obj)


@overload
def service(
    obj: None = None,
    *,
    qualifier: Qualifier | None = None,
    lifetime: InjectableLifetime = "singleton",
) -> Callable[[T], T]:
    pass


@overload
def service(
    obj: T,
    *,
    qualifier: Qualifier | None = None,
    lifetime: InjectableLifetime = "singleton",
) -> T:
    pass


def service(
    obj: T | None = None,
    *,
    qualifier: Qualifier | None = None,
    lifetime: InjectableLifetime = "singleton",
) -> T | Callable[[T], T]:
    """Mark the decorated class or function as a Wireup service.


    DEPRECATED: Use @injectable instead.
    """
    warnings.warn(
        "The @service decorator is deprecated and will be removed in a future version. Use @injectable instead.",
        FutureWarning,
        stacklevel=2,
    )
    return injectable(obj, qualifier=qualifier, lifetime=lifetime)  # type:ignore[reportReturnType, unused-ignore]


def abstract(cls: type[T]) -> type[T]:
    """Mark the decorated class as an abstract injectable.

    DEPRECATED: Use `@injectable(as_type=...)` instead.

    See the documentation for more details:
    https://maldoinc.github.io/wireup/latest/interfaces/
    """
    _register_wireup_declaration(AbstractDeclaration(cls))

    warnings.warn(
        (
            f"Deprecated: Using @abstract on {stringify_type(cls)}. "
            f"Remove the @abstract decorator and "
            f"annotate concrete implementations with `@injectable(as_type={cls.__name__})` instead. "
            "See https://maldoinc.github.io/wireup/latest/interfaces/."
        ),
        FutureWarning,
        stacklevel=2,
    )

    return cls
