from __future__ import annotations

import warnings
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from wireup.errors import UnknownOverrideRequestedError
from wireup.ioc.factory_compiler import CompiledFactory, FactoryCompiler
from wireup.ioc.types import InjectableOverride, Qualifier, get_container_object_id

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

    from wireup.ioc.types import ContainerObjectIdentifier


@dataclass(slots=True)
class _OverrideFrame:
    new_value: Any
    original_factory: CompiledFactory
    original_scoped_factory: CompiledFactory


@dataclass(slots=True)
class _GetActiveOverrideResult:
    found: bool
    value: Any


class OverrideManager:
    """Enables overriding of injectables registered with the container."""

    def __init__(
        self,
        is_valid_override: Callable[[type, Qualifier], bool],
        factory_compiler: FactoryCompiler,
        scoped_factory_compiler: FactoryCompiler,
    ) -> None:
        self.__is_valid_override = is_valid_override
        self._factory_compiler = factory_compiler
        self._scoped_factory_compiler = scoped_factory_compiler
        self._original_factories: dict[ContainerObjectIdentifier, list[_OverrideFrame]] = defaultdict(list)

    @contextmanager
    def __call__(self, overrides: Mapping[Any, Any]) -> Iterator[None]:
        parsed_overrides: list[tuple[type[Any], Qualifier | None, Any]] = []
        for key, new in overrides.items():
            if isinstance(key, tuple):
                target, qualifier = key  # pyright: ignore[reportUnknownVariableType]
            else:
                target, qualifier = key, None

            parsed_overrides.append((target, qualifier, new))  # pyright: ignore[reportUnknownArgumentType]

        # Track only the overrides that were applied, so that if `set` fails partway through
        # only those are undone and overrides from an enclosing context are left untouched.
        applied_overrides: list[tuple[type[Any], Qualifier | None]] = []
        try:
            for target, qualifier, new in parsed_overrides:
                self.set(target, new, qualifier)
                applied_overrides.append((target, qualifier))
            yield
        finally:
            for target, qualifier in applied_overrides:
                self.delete(target, qualifier)

    def _compiler_override_obj_id(
        self,
        compiler: FactoryCompiler,
        obj_id: ContainerObjectIdentifier,
        new: Callable[[Any], Any],
        *,
        is_async: bool = False,
    ) -> None:
        compiler.factories[obj_id] = CompiledFactory(
            factory=new,
            is_async=is_async,
        )

    def _compiler_restore_obj_id(
        self,
        compiler: FactoryCompiler,
        obj_id: ContainerObjectIdentifier,
        original: CompiledFactory,
    ) -> None:
        compiler.factories[obj_id] = original

    def set(self, target: type, new: Any, qualifier: Qualifier | None = None) -> None:
        """Override the `target` injectable with `new`.

        Future requests to inject `target` will result in `new` being injected.

        :param target: The target injectable to override.
        :param qualifier: The qualifier of the injectable to override. Set this if injectable is registered
        with the qualifier parameter set to a value.
        :param new: The new object to be injected instead of `target`.
        """
        if not self.__is_valid_override(target, qualifier):
            raise UnknownOverrideRequestedError(klass=target, qualifier=qualifier)

        obj_id = get_container_object_id(target, qualifier)

        self._original_factories[obj_id].append(
            _OverrideFrame(
                new_value=new,
                original_factory=self._factory_compiler.factories[obj_id],
                original_scoped_factory=self._scoped_factory_compiler.factories[obj_id],
            )
        )

        override_frame = self._original_factories[obj_id][-1]
        # When determining the is_async flag check both the singleton and scoped compilers.
        # For scoped lifetimes the singleton compiler has erroring stub factories which are always sync
        # in which case we need to consult the scoped compiler which has the real factories.
        is_async = override_frame.original_factory.is_async or override_frame.original_scoped_factory.is_async

        async def async_override_factory(_container: Any) -> Any:
            return new

        def override_factory(_container: Any) -> Any:
            return new

        factory = async_override_factory if is_async else override_factory

        self._compiler_override_obj_id(
            obj_id=obj_id,
            compiler=self._factory_compiler,
            new=factory,
            is_async=is_async,
        )
        self._compiler_override_obj_id(
            obj_id=obj_id,
            compiler=self._scoped_factory_compiler,
            new=factory,
            is_async=is_async,
        )

    def _restore_factory_methods(self, target: type, qualifier: Qualifier | None) -> None:
        """Restore original factory methods after override is removed."""
        obj_id = get_container_object_id(target, qualifier)

        if obj_id not in self._original_factories:
            return

        override_frame = self._original_factories[obj_id].pop()

        self._compiler_restore_obj_id(
            compiler=self._factory_compiler,
            obj_id=obj_id,
            original=override_frame.original_factory,
        )
        self._compiler_restore_obj_id(
            compiler=self._scoped_factory_compiler,
            obj_id=obj_id,
            original=override_frame.original_scoped_factory,
        )

    def _get_active_override(self, container_object_identifier: ContainerObjectIdentifier) -> _GetActiveOverrideResult:
        """Get current active override or None if not found."""
        if container_object_identifier not in self._original_factories:
            return _GetActiveOverrideResult(found=False, value=None)

        value = self._original_factories[container_object_identifier][-1].new_value
        return _GetActiveOverrideResult(found=True, value=value)

    def delete(self, target: type, qualifier: Qualifier | None = None) -> None:
        """Clear active override for the `target` injectable."""
        obj_id = get_container_object_id(target, qualifier)
        self._restore_factory_methods(target, qualifier)
        if not self._original_factories[obj_id]:
            del self._original_factories[obj_id]

    def clear(self) -> None:
        """Clear active injectable overrides."""
        for key in self._original_factories:
            if self._original_factories[key]:
                # Keep original factory only, pop all remaining overrides
                self._original_factories[key] = self._original_factories[key][:1]
                self._factory_compiler.factories[key] = self._original_factories[key][-1].original_factory
                self._scoped_factory_compiler.factories[key] = self._original_factories[key][-1].original_scoped_factory
        self._original_factories.clear()

    @contextmanager
    def injectable(self, target: type, new: Any, qualifier: Qualifier | None = None) -> Iterator[None]:
        """Override the `target` injectable with `new` for the duration of the context manager.

        Deprecated: Use `container.override` instead.

        :param target: The target injectable to override.
        :param qualifier: The qualifier of the injectable to override. Set this if injectable is registered
        with the qualifier parameter set to a value.
        :param new: The new object to be injected instead of `target`.
        """
        warnings.warn(
            "container.override.injectable()/service() is deprecated. Use container.override() instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        with self({get_container_object_id(target, qualifier): new}):
            yield

    @contextmanager
    def injectables(self, overrides: list[InjectableOverride]) -> Iterator[None]:
        """Override a number of injectables with new for the duration of the context manager.

        Deprecated: Use `container.override` instead.
        """
        warnings.warn(
            "container.override.injectables()/services() is deprecated. Use container.override() instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        with self(
            {get_container_object_id(override.target, override.qualifier): override.new for override in overrides}
        ):
            yield

    service = injectable
    services = injectables
