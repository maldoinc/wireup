from __future__ import annotations

from collections.abc import AsyncGenerator, Callable, Generator, Hashable
from dataclasses import dataclass
from enum import Enum, auto
from typing import Any, Literal

from wireup.errors import WireupError

AnyCallable = Callable[..., Any]
ExitStackEntry = tuple[Generator[Any, Any, Any] | AsyncGenerator[Any, Any], bool]
ExitStack = list[ExitStackEntry]


class InjectableType:
    """Base type for anything that should be injected using annotation hints."""

    def __getattr__(self, name: str) -> Any:
        msg = (
            f"You're trying to access the attribute '{name}' of an unresolved Wireup injectable.\n"
            "Injection is not set up correctly.\n"
            "How to fix it:\n"
            "1) Ensure your Wireup integration setup function is called for your framework.\n"
            "2) Call setup after routes/handlers are added to the app."
        )
        raise WireupError(msg)


@dataclass(frozen=True, slots=True)
class TemplatedString:
    """Wrapper for strings which contain values that must be interpolated by the configuration store.

    Use this with the special ${config_value} syntax to reference a configuration in a formatted string.
    Strings in Inject(expr="") calls are automatically wrapped.
    """

    value: str


ConfigurationReference = str | TemplatedString


@dataclass(frozen=True, slots=True)
class ConfigInjectionRequest(InjectableType):
    """Flag to indicates to the registry that this argument is a configuration value."""

    config_key: ConfigurationReference


Qualifier = Hashable
ContainerObjectIdentifier = type[Any] | tuple[type[Any], Qualifier]


def get_container_object_id(klass: type[Any], qualifier: Qualifier | None) -> ContainerObjectIdentifier:
    return klass if qualifier is None else (klass, qualifier)


@dataclass(frozen=True, slots=True)
class InjectableQualifier(InjectableType):
    """Hint the container registry which dependency to load when there are multiple ones registered with the same type.

    Use in case of interfaces where there are multiple dependencies that inherit it, but the type of the parameter
    is that of the base class acting as an interface.
    """

    qualifier: Qualifier | None


class EmptyContainerInjectionRequest(InjectableType):
    """Serves as hint for the container that it must always perform injection for this parameter.

    Instead of skipping, this would force it to throw if dependency is unknown
    """


InjectableLifetime = Literal["singleton", "scoped", "transient"]


@dataclass(frozen=True, slots=True)
class AnnotatedParameter:
    """Represent an annotated dependency parameter."""

    klass: type[Any]
    annotation: InjectableType | None = None
    has_default_value: bool = False

    @property
    def qualifier_value(self) -> Qualifier | None:
        return self.annotation.qualifier if isinstance(self.annotation, InjectableQualifier) else None

    @property
    def is_parameter(self) -> bool:
        return isinstance(self.annotation, ConfigInjectionRequest)


@dataclass(frozen=True, eq=True)
class InjectableOverride:
    """
    Data class to represent a injectable override.

    This is used to replace a dependency with a new value (mock/stub) during testing.

    :param target: The type of the dependency to override.
    :param new: The new value to use.
    :param qualifier: The qualifier of the dependency to override (if any).
    """

    target: type[Any]
    new: Any
    qualifier: Qualifier | None = None


class CallableType(Enum):
    REGULAR = auto()
    COROUTINE_FN = auto()
    GENERATOR = auto()
    ASYNC_GENERATOR = auto()


GENERATOR_CALLABLE_TYPES = {CallableType.GENERATOR, CallableType.ASYNC_GENERATOR}
ASYNC_CALLABLE_TYPES = {CallableType.ASYNC_GENERATOR, CallableType.COROUTINE_FN}
