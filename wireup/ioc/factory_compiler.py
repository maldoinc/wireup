from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, NoReturn

from wireup.codegen import Codegen
from wireup.errors import WireupError
from wireup.ioc.types import (
    GENERATOR_CALLABLE_TYPES,
    CallableType,
    ConfigInjectionRequest,
    TemplatedString,
    get_container_object_id,
)
from wireup.util import format_name

if TYPE_CHECKING:
    from collections.abc import Callable

    from wireup.ioc.container.base_container import BaseContainer
    from wireup.ioc.registry import ContainerRegistry, InjectableFactory
    from wireup.ioc.types import ContainerObjectIdentifier, Qualifier


@dataclass(slots=True)
class CompiledFactory:
    factory: Callable[[BaseContainer], Any]
    is_async: bool


_CONTAINER_SCOPE_ERROR_MSG = (
    "Scope mismatch: Cannot resolve {lifetime} injectable {fmt_klass} "
    "from the root container. "
    "Only Singleton injectables can be resolved without a scope. "
    "To resolve {lifetime} injectables, you must create a scope.\n"
    "See: https://maldoinc.github.io/wireup/latest/lifetimes_and_scopes/"
)

_WIREUP_GENERATED_FACTORY_NAME = "_wireup_factory"
_SENTINEL = object()


def _scoped_container_factory() -> NoReturn:
    msg = "Scoped container self-injection is not supported when entering a synchronous scope from an async container."
    raise WireupError(msg)


def _create_sync_singleton_instance_factory(value: Any) -> Callable[[BaseContainer], Any]:
    def _factory(_: BaseContainer) -> Any:
        return value

    return _factory


def _create_async_singleton_instance_factory(value: Any) -> Callable[[BaseContainer], Any]:
    async def _factory(_: BaseContainer) -> Any:
        return value

    return _factory


@dataclass
class GetFactoryResult:
    source: str
    is_async: bool
    needs_global_lock: bool
    config_dependencies: dict[str, Any]


class FactoryCompiler:
    __slots__ = (
        "_concurrent_scoped_access",
        "_is_scoped_container",
        "_registry",
        "_singleton_locks",
        "factories",
    )

    def __init__(
        self,
        registry: ContainerRegistry,
        *,
        is_scoped_container: bool,
        concurrent_scoped_access: bool = False,
    ) -> None:
        self._registry = registry
        self._is_scoped_container = is_scoped_container
        self._concurrent_scoped_access = concurrent_scoped_access
        self.factories: dict[ContainerObjectIdentifier, CompiledFactory] = {}
        self._singleton_locks: dict[ContainerObjectIdentifier, asyncio.Lock | threading.Lock] = {}

    def compile(self, copy_singletons_from: FactoryCompiler | None = None) -> None:
        for impl, qualifiers in self._registry.impls.items():
            for qualifier in qualifiers:
                self._compile_and_store_factory(
                    registered_type=impl,
                    impl=impl,
                    qualifier=qualifier,
                    copy_singletons_from=copy_singletons_from,
                )

        for interface, impls in self._registry.interfaces.items():
            for qualifier, impl in impls.items():
                self._compile_and_store_factory(
                    registered_type=interface,
                    impl=impl,
                    qualifier=qualifier,
                    copy_singletons_from=copy_singletons_from,
                )

    def _compile_and_store_factory(
        self,
        *,
        registered_type: type,
        impl: type,
        qualifier: Qualifier | None,
        copy_singletons_from: FactoryCompiler | None,
    ) -> None:
        obj_id = get_container_object_id(registered_type, qualifier)
        if obj_id in self.factories:
            return

        impl_obj_id = get_container_object_id(impl, qualifier)
        if (
            copy_singletons_from
            and (compiled := copy_singletons_from.factories.get(obj_id))
            and self._registry.lifetime[impl_obj_id] == "singleton"
        ):
            self.factories[obj_id] = compiled
            return

        self.factories[obj_id] = self._compile_and_create_function(
            self._registry.factories[impl_obj_id],
            registered_type,
            qualifier,
        )

    def _get_factory_code(  # noqa: C901, PLR0915
        self,
        factory: InjectableFactory,
        lifetime: str,
        *,
        is_interface: bool,
        enable_factory_replacement: bool,
    ) -> GetFactoryResult:
        cg = Codegen()

        maybe_async = "async " if factory.is_async else ""
        cache_created_instance = lifetime != "transient"
        config_dependencies: dict[str, Any] = {}
        is_singleton = lifetime == "singleton"

        def _generate_factory_body(cg: Codegen) -> None:
            kwargs = ""
            for name, dep in self._registry.dependencies[factory.factory].items():
                if isinstance(dep.annotation, ConfigInjectionRequest):
                    ns_key = f"_config_val_{name}"
                    config_dependencies[ns_key] = self._registry.parameters.get(dep.annotation.config_key)
                    kwargs += f"{name} = {ns_key}, "
                else:
                    dep_class = self._registry.get_implementation(dep.klass, dep.qualifier_value)
                    dep_qualifier = dep.qualifier_value
                    dep_impl_obj_id = get_container_object_id(dep_class, dep_qualifier)
                    dep_obj_id = get_container_object_id(dep.klass, dep_qualifier)

                    maybe_await = "await " if self._registry.factories[dep_impl_obj_id].is_async else ""
                    dep_obj_id_var = f"_dep_obj_id_{name}"
                    config_dependencies[dep_obj_id_var] = dep_obj_id
                    kwargs += f"{name} = {maybe_await}factories[{dep_obj_id_var}].factory(container), "

            if factory.callable_type in GENERATOR_CALLABLE_TYPES:
                is_async_value = factory.callable_type == CallableType.ASYNC_GENERATOR
                cg += f"generator = ORIGINAL_FACTORY({kwargs.strip()})"

                if factory.callable_type == CallableType.GENERATOR:
                    cg += "instance = next(generator)"
                else:
                    cg += "instance = await generator.__anext__()"

                if lifetime == "singleton":
                    cg += f"container._global_scope_exit_stack.append((generator, {is_async_value}))"
                else:
                    cg += f"container._current_scope_exit_stack.append((generator, {is_async_value}))"
            else:
                maybe_await = "await " if factory.callable_type == CallableType.COROUTINE_FN else ""
                cg += f"instance = {maybe_await}ORIGINAL_FACTORY({kwargs.strip()})"

            if cache_created_instance:
                cg += "storage[OBJ_ID] = instance"
                if is_interface:
                    cg += "storage[ORIGINAL_OBJ_ID] = instance"
                if is_singleton and enable_factory_replacement:
                    cg += "factories[OBJ_FACTORY_KEY].factory = _create_singleton_instance_factory(instance)"

            cg += "return instance"

        with cg.block(f"{maybe_async}def {_WIREUP_GENERATED_FACTORY_NAME}(container):"):
            if factory.factory is _scoped_container_factory:
                # Return the scope itself only if it matches the requested container type.
                # A sync scope created from an async container shares its compiler, but
                # cannot return itself as a ScopedAsyncContainer. In that case, look for
                # a provided instance below, or raise an error if none was provided.
                with cg.block("if isinstance(container, OBJ_ID):"):
                    cg += "return container"

            if cache_created_instance:
                if lifetime == "singleton":
                    cg += "storage = container._global_scope_objects"
                else:
                    cg += "storage = container._current_scope_objects"

                with cg.block("if (res := storage.get(OBJ_ID, _SENTINEL)) is not _SENTINEL:"):
                    cg += "return res"

                if lifetime == "singleton" or self._concurrent_scoped_access:
                    needs_async_lock = "True" if factory.is_async else "False"
                    lock = (
                        "_singleton_lock"
                        if lifetime == "singleton"
                        else f"container._locks.get_lock(OBJ_ID, needs_async_lock={needs_async_lock})"
                    )

                    with cg.block(f"{'async ' if factory.is_async else ''}with {lock}:"):
                        # Use Double-Checked locking for factories
                        # See: https://en.wikipedia.org/wiki/Double-checked_locking
                        with cg.block("if (res := storage.get(OBJ_ID, _SENTINEL)) is not _SENTINEL:"):
                            cg += "return res"

                        _generate_factory_body(cg)
                else:
                    _generate_factory_body(cg)
            else:
                _generate_factory_body(cg)

        return GetFactoryResult(
            source=cg.get_source(),
            is_async=factory.is_async,
            needs_global_lock=lifetime == "singleton",
            config_dependencies=config_dependencies,
        )

    def _compile_and_create_function(
        self, factory: InjectableFactory, impl: type, qualifier: Qualifier | None
    ) -> CompiledFactory:
        obj_id = get_container_object_id(impl, qualifier)
        implementation = self._registry.get_implementation(impl, qualifier)
        resolved_obj_id = get_container_object_id(implementation, qualifier)

        is_interface = self._registry.is_interface_known(impl)
        lifetime = self._registry.get_lifetime(impl, qualifier)

        # Non-singleton types cannot be resolved from the root container. Return a factory that will simply error.
        if lifetime != "singleton" and not self._is_scoped_container:
            return CompiledFactory(
                factory=FactoryCompiler._create_scope_mismatch_error_factory(impl, qualifier, lifetime),
                is_async=False,
            )

        obj_factory_key = get_container_object_id(impl, qualifier)
        result = self._get_factory_code(
            factory,
            lifetime,
            is_interface=is_interface,
            enable_factory_replacement=not factory.is_synthetic,
        )

        try:
            namespace: dict[str, Any] = {
                "factories": self.factories,
                "ORIGINAL_OBJ_ID": obj_id,
                "OBJ_ID": resolved_obj_id,
                "OBJ_FACTORY_KEY": obj_factory_key,
                "ORIGINAL_FACTORY": self._registry.factories[resolved_obj_id].factory,
                "_create_singleton_instance_factory": (
                    _create_async_singleton_instance_factory
                    if result.is_async
                    else _create_sync_singleton_instance_factory
                ),
                "TemplatedString": TemplatedString,
                "WireupError": WireupError,
                "_CONTAINER_SCOPE_ERROR_MSG": _CONTAINER_SCOPE_ERROR_MSG,
                "_SENTINEL": _SENTINEL,
                **result.config_dependencies,
            }

            if result.needs_global_lock:
                namespace["_singleton_lock"] = self._get_singleton_lock(
                    resolved_obj_id, needs_async_lock=result.is_async
                )

            compiled_code = compile(result.source, f"<{_WIREUP_GENERATED_FACTORY_NAME}_{obj_id}>", "exec")
            exec(compiled_code, namespace)  # noqa: S102

            return CompiledFactory(factory=namespace[_WIREUP_GENERATED_FACTORY_NAME], is_async=result.is_async)

        except Exception as e:
            msg = f"Failed to compile generated factory {obj_id}: {e}"
            raise WireupError(msg) from e

    def _get_singleton_lock(
        self,
        obj_id: ContainerObjectIdentifier,
        *,
        needs_async_lock: bool,
    ) -> asyncio.Lock | threading.Lock:
        """Return a lock shared by every factory that resolves to the same concrete object."""
        lock = self._singleton_locks.get(obj_id)
        if lock is None:
            lock = asyncio.Lock() if needs_async_lock else threading.Lock()
            self._singleton_locks[obj_id] = lock
        return lock

    @staticmethod
    def _create_scope_mismatch_error_factory(
        impl: type,
        qualifier: Qualifier | None,
        lifetime: str,
    ) -> Callable[[BaseContainer], Any]:
        def _factory(_: BaseContainer) -> Any:
            msg = _CONTAINER_SCOPE_ERROR_MSG.format(fmt_klass=format_name(impl, qualifier), lifetime=lifetime)
            raise WireupError(msg)

        return _factory
