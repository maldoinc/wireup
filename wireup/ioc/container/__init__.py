from __future__ import annotations

import warnings
from types import ModuleType
from typing import TYPE_CHECKING, Any, TypeVar

from wireup._annotations import AbstractDeclaration, InjectableDeclaration
from wireup._discovery import discover_wireup_registrations
from wireup.errors import WireupError
from wireup.ioc.configuration import ConfigStore
from wireup.ioc.container.async_container import AsyncContainer, ScopedAsyncContainer
from wireup.ioc.container.base_container import BaseContainer
from wireup.ioc.container.sync_container import ScopedSyncContainer, SyncContainer
from wireup.ioc.factory_compiler import FactoryCompiler, _scoped_container_factory
from wireup.ioc.override_manager import OverrideManager
from wireup.ioc.registry import ContainerRegistry

if TYPE_CHECKING:
    from collections.abc import Iterable

_ContainerT = TypeVar("_ContainerT", bound=BaseContainer)


def _create_container(  # noqa: PLR0913
    klass: type[_ContainerT],
    *,
    service_modules: Iterable[ModuleType] | None = None,
    services: Iterable[Any] | None = None,
    parameters: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
    injectables: list[Any] | None = None,
    concurrent_scoped_access: bool = False,
) -> _ContainerT:
    """Create a Wireup container.

    :param service_modules: Deprecated: Use injectables instead.
        This is a list of top-level modules containing services registered
        with `@injectable` or `@abstract`. Wireup will recursively scan the modules and register services found in them.
    :param services: Deprecated: Use injectables instead.
        A list of classes or functions decorated with `@injectable` or `@abstract` to register with the
        container instance. Use this when you want to explicitly list services.
    :param parameters: Deprecated. Parameters was renamed to config, use that instead.
    :param config: Configuration to expose to the container. Injectables or factories can
        request config via the `Inject(config="name")` annotation.
    :param injectables: A list of classes or functions decorated with `@injectable` or `@abstract` or modules containing
        injectables to register with the container instance.
    :param concurrent_scoped_access: Indicates whether the scoped container will be accessed concurrently.
        If True, the container will use locking to ensure concurrency safety when resolving scoped dependencies.
        This is useful when multiple concurrent tasks need to share the same scope.
        If False (default), no locking is used for scoped dependencies, which improves performance but assumes
        the scope is accessed by a single thread or asyncio task (e.g. standard web request).
        See: https://maldoinc.github.io/wireup/latest/lifetimes_and_scopes/#concurrent-access
    :raises WireupError: Raised if the dependencies cannot be fully resolved.
    """

    if parameters is not None:
        msg = "Parameters have been renamed to Config. Pass your configuration to the config parameter."
        warnings.warn(msg, FutureWarning, stacklevel=2)

        if config is not None:
            msg = (
                "Passing both 'parameters' and 'config' is not supported. "
                "Please use only 'config' as 'parameters' is deprecated."
            )
            raise WireupError(msg)

    if services or service_modules:
        msg = (
            "Services have been renamed to Injectables. Pass your injectables or modules containing injectables  "
            "to the injectables."
        )
        warnings.warn(msg, FutureWarning, stacklevel=2)

        if injectables:
            msg = (
                "Passing both 'injectables' and 'services'/'service_modules' is not supported. "
                "Please use only injectables as 'services'/'service_modules' is deprecated."
            )
            raise WireupError(msg)

    if injectables:
        abstracts, impls = _merge_ordered_injectables(injectables)
    else:
        abstracts, impls = _merge_definitions(service_modules, services)

    container = None

    # Always create a simple factory that returns the container instance in order to also expose itself as an injectable
    def _container_factory() -> _ContainerT:
        return container  # type:ignore[return-value]

    impls.append(InjectableDeclaration(_container_factory, as_type=klass))
    impls.append(
        InjectableDeclaration(
            _scoped_container_factory,
            lifetime="scoped",
            as_type=ScopedAsyncContainer if klass is AsyncContainer else ScopedSyncContainer,
        )
    )

    registry = ContainerRegistry(config=ConfigStore(parameters or config), abstracts=abstracts, impls=impls)
    # The container uses a dual-compiler optimization strategy:
    # 1. The singleton compiler generates optimized factories for singleton dependencies
    #    and throws errors if scoped dependencies are accessed outside a scope.
    # 2. The scoped compiler handles dependencies that require request/scope isolation.
    #
    # When entering/exiting scopes, the container switches between these compilers.
    # This eliminates the need to check lifetime rules at runtime.
    singleton_compiler = FactoryCompiler(registry, is_scoped_container=False)
    scoped_compiler = FactoryCompiler(
        registry, is_scoped_container=True, concurrent_scoped_access=concurrent_scoped_access
    )
    singleton_compiler.compile()
    scoped_compiler.compile(copy_singletons_from=singleton_compiler)

    override_manager = OverrideManager(registry.is_type_with_qualifier_known, singleton_compiler, scoped_compiler)
    container = klass(
        registry=registry,
        factory_compiler=singleton_compiler,
        scoped_compiler=scoped_compiler,
        global_scope_objects={},
        global_scope_exit_stack=[],
        override_manager=override_manager,
        concurrent_scoped_access=concurrent_scoped_access,
    )
    registry.on_change = container._recompile

    return container


def _get_declaration(obj: Any) -> AbstractDeclaration | InjectableDeclaration:
    if not hasattr(obj, "__wireup_registration__"):
        msg = f"Injectable {obj} is not decorated with @abstract or @injectable."
        raise WireupError(msg)

    return obj.__wireup_registration__  # type: ignore[no-any-return]


def _append_declaration(
    reg: AbstractDeclaration | InjectableDeclaration,
    abstracts: list[AbstractDeclaration],
    impls: list[InjectableDeclaration],
) -> None:
    if isinstance(reg, AbstractDeclaration):
        abstracts.append(reg)
    else:
        impls.append(reg)


def _merge_ordered_injectables(
    injectables: Iterable[Any],
) -> tuple[list[AbstractDeclaration], list[InjectableDeclaration]]:
    abstracts: list[AbstractDeclaration] = []
    impls: list[InjectableDeclaration] = []

    for injectable in injectables:
        if isinstance(injectable, ModuleType):
            discovered_abstracts, discovered_impls = discover_wireup_registrations([injectable])
            abstracts.extend(discovered_abstracts)
            impls.extend(discovered_impls)
        else:
            _append_declaration(_get_declaration(injectable), abstracts, impls)

    return abstracts, impls


def _merge_definitions(
    service_modules: Iterable[ModuleType] | None = None,
    services: Iterable[Any] | None = None,
) -> tuple[list[AbstractDeclaration], list[InjectableDeclaration]]:
    abstracts: list[AbstractDeclaration] = []
    impls: list[InjectableDeclaration] = []

    if services:
        for service in services:
            _append_declaration(_get_declaration(service), abstracts, impls)

    if service_modules:
        discovered_abstracts, discovered_services = discover_wireup_registrations(service_modules)
        abstracts.extend(discovered_abstracts)
        impls.extend(discovered_services)

    return abstracts, impls


def create_sync_container(  # noqa: PLR0913
    service_modules: list[ModuleType] | None = None,
    services: list[Any] | None = None,
    parameters: dict[str, Any] | None = None,
    *,
    config: dict[str, Any] | None = None,
    injectables: list[Any] | None = None,
    concurrent_scoped_access: bool = False,
) -> SyncContainer:
    """Create a synchronous Wireup container.

    See the documentation for more details:
    https://maldoinc.github.io/wireup/latest/container/

    :param config: Configuration to expose to the container. Injectables or factories can
        request config via the `Inject(config="name")` annotation.
    :param injectables: A list of classes or functions decorated with `@injectable` or `@abstract` or modules containing
        injectables to register with the container instance.
    :param service_modules: Deprecated: Use injectables instead.
    :param services: Deprecated: Use injectables instead.
    :param parameters: Deprecated. Parameters was renamed to config, use that instead.
    :param concurrent_scoped_access: Indicates whether the scoped container will be accessed concurrently.
        If True, the container will use locking to ensure concurrency safety when resolving scoped dependencies.
        This is useful when multiple concurrent tasks need to share the same scope.
        If False (default), no locking is used for scoped dependencies, which improves performance but assumes
        the scope is accessed by a single thread or asyncio task (e.g. standard web request).
        See: https://maldoinc.github.io/wireup/latest/lifetimes_and_scopes/#concurrent-access
    :raises WireupError: Raised if the dependencies cannot be fully resolved.
    """
    return _create_container(
        SyncContainer,
        service_modules=service_modules,
        services=services,
        parameters=parameters,
        config=config,
        injectables=injectables,
        concurrent_scoped_access=concurrent_scoped_access,
    )


def create_async_container(  # noqa: PLR0913
    service_modules: list[ModuleType] | None = None,
    services: list[Any] | None = None,
    parameters: dict[str, Any] | None = None,
    *,
    config: dict[str, Any] | None = None,
    injectables: list[Any] | None = None,
    concurrent_scoped_access: bool = False,
) -> AsyncContainer:
    """Create an asynchronous Wireup container.

    See the documentation for more details:
    https://maldoinc.github.io/wireup/latest/container/

    :param config: Configuration to expose to the container. Injectables or factories can
        request config via the `Inject(config="name")` annotation.
    :param injectables: A list of classes or functions decorated with `@injectable` or `@abstract` or modules containing
        injectables to register with the container instance.
    :param service_modules: Deprecated: Use injectables instead.
    :param services: Deprecated: Use injectables instead.
    :param parameters: Deprecated. Parameters was renamed to config, use that instead.
    :param concurrent_scoped_access: Indicates whether the scoped container will be accessed concurrently.
        If True, the container will use locking to ensure concurrency safety when resolving scoped dependencies.
        This is useful when multiple concurrent tasks need to share the same scope.
        If False (default), no locking is used for scoped dependencies, which improves performance but assumes
        the scope is accessed by a single thread or asyncio task (e.g. standard web request).
        See: https://maldoinc.github.io/wireup/latest/lifetimes_and_scopes/#concurrent-access
    :raises WireupError: Raised if the dependencies cannot be fully resolved.
    """
    return _create_container(
        AsyncContainer,
        service_modules=service_modules,
        services=services,
        parameters=parameters,
        config=config,
        injectables=injectables,
        concurrent_scoped_access=concurrent_scoped_access,
    )
