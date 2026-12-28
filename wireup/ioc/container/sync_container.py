from __future__ import annotations

from typing import TYPE_CHECKING, Any

from typing_extensions import Self

from wireup.ioc._exit_stack import clean_exit_stack
from wireup.ioc.container.base_container import BaseContainer

if TYPE_CHECKING:
    from types import TracebackType

    from wireup.ioc.types import ContainerObjectIdentifier


class BareSyncContainer(BaseContainer):
    __slots__ = ()

    get = BaseContainer._synchronous_get

    def close(self) -> None:
        """Close the container and clean up all resources."""
        clean_exit_stack(self._global_scope_exit_stack)


class ScopedSyncContainer(BareSyncContainer):
    __slots__ = ()

    def close(self, exc_val: BaseException | None = None) -> None:
        """Close the scope and clean up its scoped and transient dependencies.

        :param exc_val: Optional exception being handled. It is thrown into the scope's
            generator factories so they can perform conditional cleanup. It is not re-raised.

        Once closed, the scope is invalid and must not be used to resolve dependencies.
        """
        self.__exit__(None, exc_val, None)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None = None,
        exc_val: BaseException | None = None,
        _exc_tb: TracebackType | None = None,
    ) -> None:
        if self._current_scope_exit_stack:
            clean_exit_stack(self._current_scope_exit_stack, exc_val=exc_val, exc_tb=_exc_tb)


class SyncContainer(BareSyncContainer):
    __slots__ = ()

    def enter_scope(self, provided: dict[ContainerObjectIdentifier, Any] | None = None, /) -> ScopedSyncContainer:
        """Enter a new scope.

        The returned scope controls the lifetime of scoped dependencies.
        It can be used as a context manager: `with container.enter_scope() as scope:`,
        or closed explicitly via `scope.close()`.

        Scoped dependencies are created once per scope and shared within that scope.
        They are discarded when the scope is closed.

        See the documentation for more details:
        https://maldoinc.github.io/wireup/latest/lifetimes_and_scopes/#working-with-scopes
        """
        current_scope_objects = dict(provided) if provided else {}
        return ScopedSyncContainer(
            registry=self._registry,
            override_manager=self._override_mgr,
            global_scope_objects=self._global_scope_objects,
            global_scope_exit_stack=self._global_scope_exit_stack,
            current_scope_objects=current_scope_objects,
            current_scope_exit_stack=[],
            factory_compiler=self._scoped_compiler,
            scoped_compiler=self._scoped_compiler,
            concurrent_scoped_access=self._concurrent_scoped_access,
        )
