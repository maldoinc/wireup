from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Any, NamedTuple, Optional

import pytest
import wireup
from wireup._annotations import Inject, Injected, abstract, injectable
from wireup._decorators import inject_from_container
from wireup.errors import (
    DuplicateQualifierForInterfaceError,
    DuplicateServiceRegistrationError,
    UnknownServiceRequestedError,
    WireupError,
)
from wireup.ioc.configuration import ConfigStore
from wireup.ioc.container.sync_container import SyncContainer  # noqa: TC002

from test.shared.shared_services.greeter import GreeterService
from test.unit import service_refs, services
from test.unit.services.abstract_multiple_bases import FooBase, FooBaseAnother
from test.unit.services.inheritance_test import ObjWithInheritance
from test.unit.services.no_annotations.random.random_service import RandomService
from test.unit.services.no_annotations.random.truly_random_service import TrulyRandomService
from test.unit.services.with_annotations.env import EnvService
from test.unit.services.with_annotations.services import (
    Foo,
    FooImpl,
    InterfaceWithoutImpls,
    OtherFooImpl,
    ScopedService,
    TransientService,
)
from test.unit.util import run

if TYPE_CHECKING:
    from wireup.ioc.types import AnyCallable

    from test.conftest import Container


class ContainerGetParams(NamedTuple):
    service_type: type[Any]
    qualifier: str | None
    expected_type: type[Any]

    def to_pytest(self, pytest_id: str) -> Any:
        return pytest.param(
            *ContainerGetParams(
                service_type=self.service_type, qualifier=self.qualifier, expected_type=self.expected_type
            ),
            id=pytest_id,
        )


@pytest.mark.parametrize(
    ContainerGetParams._fields,
    [
        ContainerGetParams(service_type=EnvService, qualifier=None, expected_type=EnvService).to_pytest(
            "Concrete type"
        ),
        ContainerGetParams(service_type=RandomService, qualifier="foo", expected_type=RandomService).to_pytest(
            "With qualifier, from factory"
        ),
        ContainerGetParams(service_type=Foo, qualifier=None, expected_type=FooImpl).to_pytest("With qualifier"),
        ContainerGetParams(service_type=Foo, qualifier="other", expected_type=OtherFooImpl).to_pytest(
            "Resolves interface"
        ),
        ContainerGetParams(service_type=ObjWithInheritance, qualifier=None, expected_type=ObjWithInheritance).to_pytest(
            "Resolves dependencies from base classes with stringified types"
        ),
    ],
)
async def test_container_get(
    container: Container, service_type: type[Any], qualifier: str, expected_type: type[Any]
) -> None:
    res = await run(container.get(service_type, qualifier=qualifier))

    assert isinstance(res, service_type)
    assert isinstance(res, expected_type)


async def test_injects_parameters_dataclass():
    @injectable
    @dataclass
    class MyDbService:
        connection_str: Annotated[str, Inject(config="connection_str")]
        connection_str_param: Annotated[str, Inject(param="connection_str")]
        cache_dir: Annotated[str, Inject(expr="${cache_dir}/${auth.user}/db")]

    container = wireup.create_async_container(
        injectables=[MyDbService],
        config={
            "env_name": "test",
            "cache_dir": "/var/cache",
            "connection_str": "sqlite://memory",
            "auth.user": "anon",
        },
    )
    db = await container.get(MyDbService)

    assert isinstance(db, MyDbService)
    assert db.cache_dir == "/var/cache/anon/db"
    assert db.connection_str == "sqlite://memory"
    assert db.connection_str_param == "sqlite://memory"


async def test_get_unknown_class(container: Container):
    class TestGetUnknown:
        pass

    with pytest.raises(
        UnknownServiceRequestedError,
        match=re.escape(
            f"Cannot create unknown injectable {TestGetUnknown!r}. Make sure it is registered with the container."
        ),
    ):
        await run(container.get(TestGetUnknown))


async def test_container_get_interface_without_impls_raises(container: Container) -> None:
    with pytest.raises(
        WireupError,
        match=re.escape(
            f"Cannot create unknown injectable {InterfaceWithoutImpls!r}. "
            "Make sure it is registered with the container."
        ),
    ):
        await run(container.get(InterfaceWithoutImpls))


async def test_container_get_interface_unknown_impl_errors_known_impls(container: Container) -> None:
    with pytest.raises(
        WireupError,
        match=re.escape(
            f"Cannot create unknown injectable {Foo!r} "
            "with qualifier 'does-not-exist'. Make sure it is registered with the container."
        ),
    ):
        await run(container.get(Foo, qualifier="does-not-exist"))


@pytest.mark.parametrize("first", [Foo, FooImpl])
@pytest.mark.parametrize("second", [FooImpl, Foo])
async def test_container_get_interface_returns_same_instance_as_get_type(
    container: Container,
    first: type[Foo],
    second: type[FooImpl],
) -> None:
    assert await run(container.get(first)) is await run(container.get(second))


async def test_container_get_interface_returns_same_instance(container: Container) -> None:
    assert await run(container.get(Foo)) is await run(container.get(Foo))


async def test_container_get_returns_service(container: Container) -> None:
    res = await run(container.get(EnvService))

    assert isinstance(res, EnvService)
    assert res.env_name == "test"


async def test_container_params_returns_bag(container: Container) -> None:
    assert isinstance(container.params, ConfigStore)
    assert container.params.get("env_name") == "test"


async def test_container_config_returns_store(container: Container) -> None:
    assert isinstance(container.config, ConfigStore)
    assert container.config.get("env_name") == "test"


async def test_container_raises_get_transient_scoped(container: Container) -> None:
    with pytest.raises(
        WireupError,
        match=re.escape(
            "Scope mismatch: Cannot resolve transient injectable "
            f"{TransientService!r} "
            "from the root container. Only Singleton injectables can be resolved without a scope. "
            "To resolve transient injectables, you must create a scope.\n"
            "See: https://maldoinc.github.io/wireup/latest/lifetimes_and_scopes/"
        ),
    ):
        await run(container.get(TransientService))

    with pytest.raises(
        WireupError,
        match=re.escape(
            "Scope mismatch: Cannot resolve scoped injectable "
            f"{ScopedService!r} "
            "from the root container. Only Singleton injectables can be resolved without a scope. "
            "To resolve scoped injectables, you must create a scope.\n"
            "See: https://maldoinc.github.io/wireup/latest/lifetimes_and_scopes/"
        ),
    ):
        await run(container.get(ScopedService))


def test_container_reuses_singleton_instance() -> None:
    container = wireup.create_sync_container(injectables=[Foo, FooImpl])

    assert container.get(FooImpl) is container.get(FooImpl)


async def test_raises_on_unknown_dependency(container: Container):
    class UnknownDep: ...

    with pytest.raises(UnknownServiceRequestedError):
        await run(container.get(UnknownDep))


async def test_works_simple_get_instance_with_other_service_injected(container: Container):
    truly_random = await run(container.get(TrulyRandomService, qualifier="foo"))
    assert isinstance(truly_random, TrulyRandomService)
    assert truly_random.get_truly_random() == 5


def test_get_class_with_param_bindings() -> None:
    @injectable
    class ServiceWithParams:
        def __init__(
            self,
            connection_str: Annotated[str, Inject(config="connection_str")],
            cache_dir: Annotated[str, Inject(expr="${cache_dir}/etc")],
        ) -> None:
            self.connection_str = connection_str
            self.cache_dir = cache_dir

    container = wireup.create_sync_container(
        injectables=[ServiceWithParams], config={"connection_str": "sqlite://memory", "cache_dir": "/var/cache"}
    )
    svc = container.get(ServiceWithParams)

    assert svc.connection_str == "sqlite://memory"
    assert svc.cache_dir == "/var/cache/etc"


def test_allows_duplicate_same_definition():
    @injectable
    class Multiple: ...

    container = wireup.create_sync_container(injectables=[Multiple, Multiple])
    assert isinstance(container.get(Multiple), Multiple)


def test_raises_multiple_definitions_for_different_providers():
    @injectable
    class Multiple: ...

    @injectable
    def make_multiple():
        return Multiple()

    make_multiple.__annotations__["return"] = Multiple

    with pytest.raises(
        DuplicateServiceRegistrationError,
        match=re.escape(f"Cannot register type {Multiple!r} as it already exists."),
    ):
        wireup.create_sync_container(injectables=[Multiple, make_multiple])


def test_register_same_qualifier_should_raise():
    @abstract
    class F1Base: ...

    @injectable(qualifier="f1")
    class F1(F1Base): ...

    @injectable(qualifier="f1")
    class F11(F1Base): ...

    with pytest.raises(
        DuplicateQualifierForInterfaceError,
        match=re.escape(
            f"Cannot register implementation class {F11!r} with qualifier 'f1' for {F1Base} as it already exists",
        ),
    ):
        wireup.create_async_container(injectables=[F1Base, F1, F11])


async def test_injects_qualifiers():
    @abstract
    class FBase: ...

    @injectable
    class FDefault(FBase): ...

    @injectable(qualifier="f1")
    class F1(FBase): ...

    @injectable(qualifier="f2")
    class F2(FBase): ...

    container = wireup.create_async_container(injectables=[FBase, FDefault, F1, F2])
    assert isinstance(await container.get(FBase), FDefault)
    assert isinstance(await container.get(FBase, "f1"), F1)
    assert isinstance(await container.get(FBase, "f2"), F2)


def test_services_from_multiple_bases_are_injected():
    container = wireup.create_sync_container(
        injectables=[services], config={"env_name": "test", "env": "test", "name": "foo"}
    )

    foo = container.get(FooBase)
    assert foo.foo == "bar_multiple_bases"

    foo_another = container.get(FooBaseAnother)
    assert foo_another.foo == "bar_multiple_bases"


def test_impl_with_diamond_interface_hierarchy_is_registered_for_every_interface():
    @abstract
    class Root: ...

    @abstract
    class Left(Root): ...

    @abstract
    class Right(Root): ...

    @injectable
    class Impl(Left, Right): ...

    container = wireup.create_sync_container(injectables=[Root, Left, Right, Impl])
    impl = container.get(Impl)

    assert container.get(Root) is impl
    assert container.get(Left) is impl
    assert container.get(Right) is impl


def test_diamond_interface_hierarchy_still_detects_qualifier_conflicts():
    @abstract
    class Root: ...

    @abstract
    class Left(Root): ...

    @abstract
    class Right(Root): ...

    @injectable
    class Impl(Left, Right): ...

    @injectable
    class Other(Root): ...

    with pytest.raises(
        DuplicateQualifierForInterfaceError,
        match=re.escape(
            f"Cannot register implementation class {Other!r} for {Root} as it already exists",
        ),
    ):
        wireup.create_sync_container(injectables=[Root, Left, Right, Impl, Other])


def test_inject_qualifier_on_unknown_type():
    with pytest.raises(
        UnknownServiceRequestedError,
        match=re.escape(
            f"Cannot create unknown injectable {str!r} with qualifier '{__name__}'. "
            "Make sure it is registered with the container."
        ),
    ):
        wireup.create_sync_container().get(str, qualifier=__name__)


def test_container_deduplicates_services_from_multiple_modules() -> None:
    # service_refs imports classes with @injectable from services.
    # This should not result in a duplicate error since the container should deduplicate classes
    # when imported from multiple modules.
    wireup.create_async_container(injectables=[services, service_refs], config={"env_name": "test"})


def test_container_properly_caches_none_result() -> None:
    counter = 0

    @wireup.injectable
    def make_none() -> RandomService | None:
        nonlocal counter
        counter += 1

        return None

    container = wireup.create_sync_container(injectables=[make_none])
    assert container.get(RandomService) is container.get(RandomService)
    assert counter == 1


def test_container_handles_optional_types_as_aliased() -> None:
    counter = 0

    @wireup.injectable
    def make_none() -> RandomService | None:
        nonlocal counter
        counter += 1

        return None

    container = wireup.create_sync_container(injectables=[make_none])
    assert container.get(RandomService | None) is container.get(Optional[RandomService])  # noqa: UP045
    assert container.get(RandomService | None) is container.get(None | RandomService)
    assert container.get(RandomService) is container.get(RandomService | None)
    assert counter == 1


def test_container_handles_optional_types_as_aliased_optional_t_factory() -> None:
    counter = 0

    @wireup.injectable
    def make_none() -> Optional[RandomService]:  # noqa: UP045
        nonlocal counter
        counter += 1

        return None

    container = wireup.create_sync_container(injectables=[make_none])
    assert container.get(RandomService | None) is container.get(Optional[RandomService])  # noqa: UP045
    assert container.get(RandomService | None) is container.get(None | RandomService)
    assert container.get(RandomService) is container.get(RandomService | None)
    assert counter == 1


def test_container_config_compat() -> None:
    container = wireup.create_sync_container(injectables=[], parameters={"foo": "bar"})

    assert container.params.get("foo") == "bar"

    @wireup.inject_from_container(container)
    def main(foo: Annotated[str, Inject(param="foo")]) -> None:
        assert foo == "bar"

    main()


async def test_async_container_config_compat() -> None:
    container = wireup.create_async_container(injectables=[], parameters={"foo": "bar"})

    assert container.params.get("foo") == "bar"

    @wireup.inject_from_container(container)
    async def main(foo: Annotated[str, Inject(param="foo")]) -> None:
        assert foo == "bar"

    await main()


def test_container_registers_services_compat() -> None:
    @wireup.service
    class BackwardsCompatService: ...

    with pytest.warns(FutureWarning, match="Services have been renamed to Injectables"):
        container = wireup.create_sync_container(
            service_modules=[services],
            parameters={"env_name": "test"},
            services=[BackwardsCompatService],
        )

    assert isinstance(container.get(RandomService, qualifier="foo"), RandomService)
    assert isinstance(container.get(BackwardsCompatService), BackwardsCompatService)


async def test_container_get_self(container: Container) -> None:
    assert await run(container.get(type(container))) is container


def test_container_injectable_depends_on_container() -> None:
    @injectable
    class NeedsContainer:
        def __init__(self, container: SyncContainer) -> None:
            self.container = container

    container = wireup.create_sync_container(injectables=[NeedsContainer])

    assert container.get(NeedsContainer).container is container


def test_container_injectable_depends_on_container_task_scheduler() -> None:
    @injectable
    class TaskScheduler:
        def __init__(self, container: SyncContainer) -> None:
            self.container = container

        def schedule(self, fn: AnyCallable, *args: Any, **kwargs: Any) -> Any:
            return inject_from_container(self.container)(fn)(*args, **kwargs)

    container = wireup.create_sync_container(injectables=[TaskScheduler, GreeterService])

    def greet(name: str, greeter: Injected[GreeterService]) -> str:
        return greeter.greet(name)

    assert container.get(TaskScheduler).schedule(greet, name="Wireup") == "Hello Wireup"


@injectable
class _FallbackInjectService:
    pass


def test_inject_empty_config_param_and_expr() -> None:
    container = wireup.create_sync_container(
        injectables=[_FallbackInjectService],
        config={"": "empty_val", "k": "v"},
    )

    @wireup.inject_from_container(container)
    def target(
        empty_expr: Annotated[str, Inject(expr="")],
        empty_config: Annotated[str, Inject(config="")],
        expr_val: Annotated[str, Inject(expr="${k}")],
        cfg_val: Annotated[str, Inject(config="k")],
        service: Annotated[_FallbackInjectService, Inject()],
    ) -> tuple[str, str, str, str, bool]:
        return empty_expr, empty_config, expr_val, cfg_val, isinstance(service, _FallbackInjectService)

    assert target() == ("", "empty_val", "v", "v", True)

    with pytest.warns(
        FutureWarning,
        match='Parameters have been renamed to Config\\. Use `Inject\\(config=""\\)` instead\\.',
    ):

        @wireup.inject_from_container(container)
        def legacy_param(val: Annotated[str, Inject(param="")]) -> str:
            return val

    assert legacy_param() == "empty_val"

    empty_container = wireup.create_sync_container()
    with pytest.raises(
        ValueError,
        match=re.escape("Provided config key format is invalid: ''"),
    ):

        @wireup.inject_from_container(empty_container)
        def missing_empty_config(_val: Annotated[str, Inject(config="")]) -> None:
            pass


@pytest.mark.parametrize("qualifier", [0, "", False], ids=["zero", "empty", "false"])
def test_unknown_service_error_preserves_falsy_qualifier(qualifier: object) -> None:
    container = wireup.create_sync_container()

    with pytest.raises(
        UnknownServiceRequestedError,
        match=re.escape(f"Cannot create unknown injectable {str!r} with qualifier '{qualifier}'."),
    ):
        container.get(str, qualifier=qualifier)  # type: ignore[arg-type]


@pytest.mark.filterwarnings("ignore:Deprecated:FutureWarning")
def test_mixed_abstract_and_as_type_registration_is_order_independent() -> None:
    @abstract
    class Interface:
        pass

    @injectable(as_type=Interface)
    class ViaAsType(Interface):
        pass

    @injectable
    class ViaDiscovery(Interface):
        pass

    for injectables in (
        [Interface, ViaAsType, ViaDiscovery],
        [Interface, ViaDiscovery, ViaAsType],
    ):
        with pytest.raises(
            DuplicateServiceRegistrationError,
            match=re.escape(f"Cannot register type {Interface!r} as it already exists."),
        ):
            wireup.create_sync_container(injectables=injectables)
