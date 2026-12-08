from __future__ import annotations

import warnings
from typing import (
    TYPE_CHECKING,
    Any,
    TypeVar,
    overload,
)

from wireup.errors import (
    UnknownServiceRequestedError,
    WireupError,
)
from wireup.ioc.container.lock_registry import LockRegistry
from wireup.util import stringify_type

if TYPE_CHECKING:
    from collections.abc import Callable

    from wireup.ioc.configuration import ConfigStore
    from wireup.ioc.factory_compiler import FactoryCompiler
    from wireup.ioc.override_manager import OverrideManager
    from wireup.ioc.registry import ContainerRegistry
    from wireup.ioc.types import (
        ContainerObjectIdentifier,
        ExitStack,
        Qualifier,
    )

T = TypeVar("T")


class BaseContainer:
    __slots__ = (
        "_compiler",
        "_concurrent_scoped_access",
        "_current_scope_exit_stack",
        "_current_scope_objects",
        "_factories",
        "_global_scope_exit_stack",
        "_global_scope_objects",
        "_locks",
        "_override_mgr",
        "_registry",
        "_scoped_compiler",
    )

    def __init__(  # noqa: PLR0913, PLR0917
        self,
        registry: ContainerRegistry,
        override_manager: OverrideManager,
        factory_compiler: FactoryCompiler,
        scoped_compiler: FactoryCompiler,
        global_scope_objects: dict[ContainerObjectIdentifier, Any],
        global_scope_exit_stack: ExitStack,
        current_scope_objects: dict[ContainerObjectIdentifier, Any] | None = None,
        current_scope_exit_stack: ExitStack | None = None,
        *,
        concurrent_scoped_access: bool = False,
    ) -> None:
        self._registry = registry
        self._override_mgr = override_manager
        self._global_scope_objects = global_scope_objects
        self._global_scope_exit_stack = global_scope_exit_stack
        self._current_scope_objects = current_scope_objects
        self._current_scope_exit_stack = current_scope_exit_stack
        self._compiler = factory_compiler
        self._scoped_compiler = scoped_compiler
        self._concurrent_scoped_access = concurrent_scoped_access
        self._factories = self._compiler.factories
        self._locks: LockRegistry | None = LockRegistry() if concurrent_scoped_access else None

    @property
    def params(self) -> ConfigStore:
        """Configuration associated with this container."""
        msg = "Parameters have been renamed to Config. Use `container.config` instead of `container.params`."
        warnings.warn(msg, FutureWarning, stacklevel=2)
        return self._registry.parameters

    @property
    def config(self) -> ConfigStore:
        """Configuration associated with this container."""
        return self._registry.parameters

    @property
    def override(self) -> OverrideManager:
        """Override injectables at runtime, typically for testing.

        Accepts a mapping from injectable types to replacement values:

        ```python
        with container.override({Database: mock_db}):
            ...  # All injections of Database use mock_db
        ```

        Override multiple at once:

        ```python
        with container.override({
            UserService: mock_user_service,
            EmailClient: mock_email_client,
        }):
            ...
        ```

        For qualified injectables, build the key with ``qualified()``:

        ```python
        from wireup import qualified

        with container.override({qualified(Database, "cache"): mock_cache_db}):
            ...
        ```

        Also provides ``.set()``, ``.delete()``, and ``.clear()`` methods
        for manual control outside a context manager.

        Overrides only affect *future* injection requests. Already-created singletons or scoped
        objects are not rebuilt when their dependencies are overridden.
        Apply overrides before the first resolution of the object you want to affect.

        See: https://maldoinc.github.io/wireup/latest/testing/
        """
        return self._override_mgr

    def _optional_compat_klass(self, klass: Callable[..., T] | None, qualifier: Qualifier | None) -> Any:
        """Backwards-compat fallback for ``container.get``.

        A factory registered as ``Optional[T]`` is also retrievable via ``container.get(T)``,
        but that access is deprecated: use ``container.get(T | None)`` instead.
        Returns ``T | None`` when that registration exists (so the caller can resolve against it),
        otherwise ``None``. Only applies to ``container.get``; injected dependencies resolve by
        their actual annotated type.
        """
        if klass is None:
            return None

        if klass is None:
            return None

        try:
            optional_klass = klass | None  # type: ignore[operator]
        except TypeError:
            return None

        obj_id = optional_klass if qualifier is None else (optional_klass, qualifier)
        if obj_id not in self._factories:
            return None

        type_name = klass.__name__ if isinstance(klass, type) else stringify_type(klass)
        deprecated_msg = (
            f"Deprecated: {stringify_type(klass)} was registered as optional "
            f"and retrieving it via container.get({type_name}) is deprecated. "
            f"Please use container.get({type_name} | None) or container.get(Optional[{type_name}]) instead."
        )
        # Stack: user code -> get/_synchronous_get -> _optional_compat_klass -> warn.
        warnings.warn(deprecated_msg, DeprecationWarning, stacklevel=3)

        return optional_klass

    @overload
    def _synchronous_get(self, klass: type[T], qualifier: Qualifier | None = None) -> T: ...
    @overload
    def _synchronous_get(self, klass: Callable[..., T], qualifier: Qualifier | None = None) -> T: ...

    def _synchronous_get(
        self,
        klass: Callable[..., T],
        qualifier: Qualifier | None = None,
    ) -> T | None:
        """Get an instance of the requested type.
        :param qualifier: Qualifier for the class if it was registered with one.
        :param klass: Class of the dependency already registered in the container.
        :return: An instance of the requested object. Always returns an existing instance when one is available.
        """
        obj_id: ContainerObjectIdentifier = klass if qualifier is None else (klass, qualifier)  # type: ignore[assignment]

        if compiled_factory := self._factories.get(obj_id):
            if compiled_factory.is_async:
                # If the dependency is async, we cannot call the compiled factory in a synchronous context.
                # However, if it was already instantiated we can return the cached instance.
                active_override = self._override_mgr._get_active_override(obj_id)
                if active_override.found:
                    return active_override.value  # type:ignore[no-any-return]

                if obj_id in self._global_scope_objects:
                    return self._global_scope_objects[obj_id]  # type:ignore[no-any-return]

                if self._current_scope_objects is not None and obj_id in self._current_scope_objects:
                    return self._current_scope_objects[obj_id]  # type:ignore[no-any-return]

                msg = (
                    f"{klass} is an async dependency and it cannot be created in a synchronous context. "
                    "Create and use an async container via wireup.create_async_container."
                )
                raise WireupError(msg)

            return compiled_factory.factory(self)  # type:ignore[no-any-return]

        if (optional_klass := self._optional_compat_klass(klass, qualifier)) is not None:
            return self._synchronous_get(optional_klass, qualifier)  # type: ignore[no-any-return]

        raise UnknownServiceRequestedError(klass, qualifier)

    def _recompile(self) -> None:
        """Update internal container state after registry changes"""
        self._compiler.compile()
        self._scoped_compiler.compile(copy_singletons_from=self._compiler)

    def has(self, klass: Any, qualifier: Qualifier | None = None) -> bool:
        """Determine whether the given container instance contains a registration for the given type and qualifier."""
        return self._registry.is_type_with_qualifier_known(klass, qualifier)
