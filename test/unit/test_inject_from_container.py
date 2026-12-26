import contextlib
import re
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from typing import Annotated, NewType, Optional

import pytest
import wireup
from wireup import Inject, Injected, create_sync_container, inject_from_container, injectable, service
from wireup._decorators import inject_from_container_unchecked
from wireup.errors import WireupError
from wireup.ioc.container.async_container import ScopedAsyncContainer
from wireup.ioc.container.sync_container import ScopedSyncContainer

from test.conftest import Container
from test.unit import services
from test.unit.services.async_reg import AsyncDependency, make_async_dependency
from test.unit.services.no_annotations.random.random_service import RandomService
from test.unit.services.with_annotations.services import Foo, FooImpl, OtherFooImpl, random_service_factory

# CPython renders id() as uppercase hex on Windows and lowercase elsewhere.
HEX_ADDR = r"0x[0-9a-fA-F]+"


async def test_injects_targets(container: Container) -> None:
    class NotManagedByWireup: ...

    @inject_from_container(container)
    def target(
        foo: Injected[Foo],
        other_foo: Annotated[Foo, Inject(qualifier="other")],
        random_service: Annotated[RandomService, Inject(qualifier="foo")],
        env_name: Annotated[str, Inject(config="env_name")],
        env_env: Annotated[str, Inject(expr="${env_name}-${env_name}")],
        not_managed_by_wireup: NotManagedByWireup,
    ) -> None:
        assert isinstance(foo, Foo)
        assert isinstance(foo, FooImpl)

        assert isinstance(other_foo, Foo)
        assert isinstance(other_foo, OtherFooImpl)

        assert random_service.get_random() == 4
        assert env_name == "test"
        assert env_env == "test-test"
        assert isinstance(not_managed_by_wireup, NotManagedByWireup)

    target(not_managed_by_wireup=NotManagedByWireup())


async def test_injects_targets_async() -> None:
    container = wireup.create_async_container(injectables=[services], config={"env_name": "test"})

    class NotManagedByWireup: ...

    @inject_from_container(container)
    def target(
        foo: Injected[Foo],
        other_foo: Annotated[Foo, Inject(qualifier="other")],
        random_service: Annotated[RandomService, Inject(qualifier="foo")],
        env_name: Annotated[str, Inject(config="env_name")],
        env_env: Annotated[str, Inject(expr="${env_name}-${env_name}")],
        not_managed_by_wireup: NotManagedByWireup,
    ) -> None:
        assert isinstance(foo, Foo)
        assert isinstance(foo, FooImpl)

        assert isinstance(other_foo, Foo)
        assert isinstance(other_foo, OtherFooImpl)

        assert random_service.get_random() == 4
        assert env_name == "test"
        assert env_env == "test-test"
        assert isinstance(not_managed_by_wireup, NotManagedByWireup)

    @inject_from_container(container)
    async def async_target(
        foo: Injected[Foo],
        other_foo: Annotated[Foo, Inject(qualifier="other")],
        random_service: Annotated[RandomService, Inject(qualifier="foo")],
        env_name: Annotated[str, Inject(config="env_name")],
        env_env: Annotated[str, Inject(expr="${env_name}-${env_name}")],
        not_managed_by_wireup: NotManagedByWireup,
    ) -> None:
        assert isinstance(foo, Foo)
        assert isinstance(foo, FooImpl)

        assert isinstance(other_foo, Foo)
        assert isinstance(other_foo, OtherFooImpl)

        assert random_service.get_random() == 4
        assert env_name == "test"
        assert env_env == "test-test"
        assert isinstance(not_managed_by_wireup, NotManagedByWireup)

    target(not_managed_by_wireup=NotManagedByWireup())
    await async_target(not_managed_by_wireup=NotManagedByWireup())


def test_inject_from_container_unchecked_config() -> None:
    container = wireup.create_sync_container(config={"env_name": "test"})

    with container.enter_scope() as scoped:

        @inject_from_container_unchecked(lambda: scoped)
        def target(env_name: Annotated[str, Inject(config="env_name")]) -> str:
            return env_name

        assert target() == "test"


async def test_inject_from_container_unchecked_with_async_scope_and_override() -> None:
    class Dep:
        pass

    @injectable(lifetime="scoped")
    async def make_dep() -> Dep:
        return Dep()

    @injectable(lifetime="transient")
    class Consumer:
        def __init__(self, dep: Dep):
            self.dep = dep

    container = wireup.create_async_container(injectables=[make_dep, Consumer])

    async with container.enter_scope() as scoped:

        @inject_from_container_unchecked(lambda: scoped)
        async def target(dep: Injected[Dep], consumer: Injected[Consumer]) -> tuple[Dep, Consumer]:
            return dep, consumer

        class OverrideDep:
            pass

        override = OverrideDep()
        with container.override({Dep: override}):
            dep, consumer = await target()
            assert dep is override
            assert consumer.dep is override

        dep, consumer = await target()
        assert isinstance(dep, Dep)
        assert isinstance(consumer.dep, Dep)


@pytest.mark.parametrize("qualifier", [None, "foo"])
async def test_raises_on_unknown_service(container: Container, qualifier: str) -> None:
    class NotManagedByWireup: ...

    expected_qualifier_str = f" with qualifier '{qualifier}'" if qualifier else ""
    with pytest.raises(
        WireupError,
        match=(
            rf"Parameter 'not_managed_by_wireup' of <function .*test_raises_on_unknown_service.*\._ at {HEX_ADDR}> "
            + re.escape(f"has an unknown dependency on {NotManagedByWireup!r}{expected_qualifier_str}.")
        ),
    ):

        @inject_from_container(container)
        def _(
            not_managed_by_wireup: Annotated[NotManagedByWireup, Inject(qualifier=qualifier)],
        ) -> None: ...


async def test_raises_on_unknown_parameter(container: Container) -> None:
    with pytest.raises(
        WireupError,
        match=(
            rf"Parameter 'not_managed_by_wireup' of <function .*test_raises_on_unknown_parameter.*\._ at {HEX_ADDR}> "
            + re.escape("depends on an unknown Wireup config key 'invalid'.")
        ),
    ):

        @inject_from_container(container)
        def _(
            not_managed_by_wireup: Annotated[str, Inject(config="invalid")],
        ) -> None: ...


async def test_unknown_service_without_default_value() -> None:
    class UnknownClass: ...

    @service
    class BarWithoutDefaultValue:
        def __init__(self, unknown_class: UnknownClass) -> None:
            self.unknown_class = unknown_class

    with pytest.raises(
        WireupError,
        match=re.escape(
            f"Parameter 'unknown_class' of {BarWithoutDefaultValue!r} has an unknown dependency on {UnknownClass!r}."
        ),
    ):
        container = wireup.create_async_container(services=[BarWithoutDefaultValue])

        @inject_from_container(container)
        def _(
            _: Annotated[BarWithoutDefaultValue, Inject()],
        ) -> None: ...


async def test_unknown_service_with_default_value() -> None:
    class UnknownClass: ...

    @service
    class BarWithDefaultValue:
        def __init__(self, unknown_class: UnknownClass | None = None) -> None:
            self.unknown_class = unknown_class

    container = wireup.create_async_container(services=[BarWithDefaultValue])

    @inject_from_container(container)
    def target(service: Injected[BarWithDefaultValue]) -> BarWithDefaultValue:
        return service

    result = target()
    assert isinstance(result, BarWithDefaultValue)
    assert result.unknown_class is None


async def test_injects_service_with_provided_async_scoped_container() -> None:
    container = wireup.create_async_container(injectables=[services], config={"env_name": "test"})

    async with container.enter_scope() as scoped:

        @inject_from_container(container, lambda: scoped)
        def target(rand_service: Annotated[RandomService, Inject(qualifier="foo")]) -> None:
            assert isinstance(rand_service, RandomService)

        target()


def test_injects_scoped_sync_container_from_scope() -> None:
    container = create_sync_container()

    with container.enter_scope() as scoped:

        @inject_from_container(container, lambda: scoped)
        def target(current_scope: Injected[ScopedSyncContainer]) -> ScopedSyncContainer:
            return current_scope

        assert target() is scoped


async def test_injects_scoped_async_container_from_scope() -> None:
    container = wireup.create_async_container()

    async with container.enter_scope() as scoped:

        @inject_from_container(container, lambda: scoped)
        async def target(current_scope: Injected[ScopedAsyncContainer]) -> ScopedAsyncContainer:
            return current_scope

        assert await target() is scoped


def test_inject_from_container_falsy_qualifier_injected() -> None:
    @injectable(qualifier="")
    @dataclass
    class EmptyQualifierService:
        name: str = "empty"

    container = wireup.create_sync_container(injectables=[EmptyQualifierService])

    @inject_from_container_unchecked(container.enter_scope)
    def target(
        svc: Annotated[EmptyQualifierService, Inject(qualifier="")],
    ) -> None:
        assert isinstance(svc, EmptyQualifierService)
        assert svc.name == "empty"

    target()


async def test_container_sync_raises_async_def() -> None:
    container = wireup.create_sync_container(injectables=[services], config={"env_name": "test"})

    with pytest.raises(
        WireupError,
        match=re.escape(
            "Sync container cannot perform injection on async targets. "
            "Create an async container via wireup.create_async_container."
        ),
    ):

        @inject_from_container(container)
        async def _(rand_service: Annotated[RandomService, Inject(qualifier="foo")]) -> None:
            assert isinstance(rand_service, RandomService)


async def test_container_sync_skips_async_target_without_wireup_parameters() -> None:
    # Sync container skips async injection targets that have no dependencies to be injected.
    container = wireup.create_sync_container()

    async def target(manual: str) -> str:
        return manual

    decorated = inject_from_container(container)(target)
    assert decorated is target


def test_autowire_supports_multiple_containers_does_not_patch_function():
    c1 = wireup.create_sync_container(injectables=[services], config={"env_name": "test"})
    c2 = wireup.create_sync_container(injectables=[services], config={"env_name": "test"})

    def inner(foo: Annotated[Foo, Inject()], p1: Annotated[str, Inject(config="env_name")]):
        assert isinstance(foo, Foo)
        assert p1 == "test"

    inject_from_container(c1)(inner)()
    inject_from_container(c2)(inner)()


def test_container_overrides_passed_parameters():
    c1 = wireup.create_sync_container(injectables=[services], config={"env_name": "test"})

    def inner(foo: Annotated[Foo, Inject()], p1: Annotated[str, Inject(config="env_name")]):
        assert isinstance(foo, Foo)
        assert p1 == "test"

    inject_from_container(c1)(inner)(p1="bar")


def test_container_wires_none_values_from_parameter_bag():
    container = wireup.create_async_container(config={"foo": None})

    @inject_from_container(container)
    def inner(name: Annotated[str, Inject(config="foo")], name2: Annotated[str, Inject(config="foo")]):
        assert name is None
        assert name2 is None

    inner()


def test_injects_ctor():
    container = wireup.create_async_container(injectables=[random_service_factory], config={"env": "test"})

    class Dummy:
        @inject_from_container(container)
        def __init__(
            self,
            rand_service: Annotated[RandomService, Inject(qualifier="foo")],
            env: Annotated[str, Inject(config="env")],
        ):
            self.env = env
            self.rand_service = rand_service

        def do_thing(self):
            return f"Running in {self.env} with a result of {self.rand_service.get_random()}"

    dummy = Dummy()
    assert dummy.do_thing() == "Running in test with a result of 4"


def test_inject_from_container_handles_optionals() -> None:
    class MaybeThing: ...

    def make_maybe_thing() -> MaybeThing | None:
        return None

    class Thing: ...

    def make_thing(_thing2: MaybeThing | None) -> Thing:
        return Thing()

    container = wireup.create_sync_container(
        injectables=[wireup.injectable(make_maybe_thing), wireup.injectable(make_thing)]
    )

    @wireup.inject_from_container(container)
    def main(maybe_thing: Injected[MaybeThing | None], thing: Injected[Thing]):
        assert maybe_thing is None
        assert isinstance(thing, Thing)

    main()


async def test_target_exception_reaches_generator_cleanup_and_propagates() -> None:
    Something = NewType("Something", str)
    error = ValueError("boom!")
    cleanup_errors: list[ValueError] = []

    @wireup.injectable(lifetime="scoped")
    async def f1() -> AsyncIterator[Something]:
        try:
            yield Something("Something")
        except ValueError as exc:
            cleanup_errors.append(exc)

    c = wireup.create_async_container(injectables=[f1])

    @inject_from_container(c)
    async def main(value: Injected[Something]) -> None:
        assert value == "Something"
        raise error

    with pytest.raises(ValueError, match=r"^boom!$") as exc_info:
        await main()

    assert exc_info.value is error
    assert cleanup_errors == [error]


def test_inject_from_container_generator(container: Container) -> None:
    @inject_from_container(container)
    def generator_target(
        foo: Injected[Foo],
        env_name: Annotated[str, Inject(config="env_name")],
    ) -> Iterator[str]:
        assert isinstance(foo, Foo)
        assert env_name == "test"
        yield env_name
        yield "after_yield"

    gen = generator_target()
    assert next(gen) == "test"
    assert next(gen) == "after_yield"
    with pytest.raises(StopIteration):
        next(gen)


def test_inject_from_container_context_manager(container: Container) -> None:
    # Test that inject_from_container works with contextlib.contextmanager targets

    @inject_from_container(container)
    @contextlib.contextmanager
    def _context_manager_target(
        foo: Injected[Foo],
        env_name: Annotated[str, Inject(config="env_name")],
    ) -> Iterator[str]:
        assert isinstance(foo, Foo)
        assert env_name == "test"
        yield env_name

    with _context_manager_target() as val:
        assert val == "test"


async def test_inject_from_container_async_generator() -> None:
    container = wireup.create_async_container(injectables=[services], config={"env_name": "test"})

    @inject_from_container(container)
    async def async_generator_target(
        foo: Injected[Foo],
        env_name: Annotated[str, Inject(config="env_name")],
    ) -> AsyncIterator[str]:
        assert isinstance(foo, Foo)
        assert env_name == "test"
        yield env_name
        yield "after_yield"

    gen = async_generator_target()
    assert await gen.__anext__() == "test"
    assert await gen.__anext__() == "after_yield"
    with pytest.raises(StopAsyncIteration):
        await gen.__anext__()


async def test_inject_from_container_async_generator_closes_target_on_early_close() -> None:
    container = wireup.create_async_container(config={"env_name": "test"})
    closed = False

    @inject_from_container(container)
    async def async_generator_target(
        env_name: Annotated[str, Inject(config="env_name")],
    ) -> AsyncIterator[str]:
        nonlocal closed
        try:
            yield env_name
            yield "after_yield"
        finally:
            closed = True

    gen = async_generator_target()
    assert await gen.__anext__() == "test"
    await gen.aclose()
    assert closed


async def test_async_injects_sync_reuses_async_dependency_in_sync_context() -> None:
    container = wireup.create_async_container(injectables=[make_async_dependency])

    # Injection fails here since the current sync scope cannot create the async dependency.
    @inject_from_container(container)
    def sync_func_fail(a: Injected[AsyncDependency]) -> None:
        pass

    with pytest.raises(WireupError, match="is an async dependency and it cannot be created in a synchronous context"):
        sync_func_fail()

    inst = await container.get(AsyncDependency)

    # Dependency is already created so just reuse the instance.
    @inject_from_container(container)
    def sync_func_success(a: Injected[AsyncDependency]) -> AsyncDependency:
        return a

    assert sync_func_success() is inst


def test_async_override_with_sync_value_in_sync_context(container: Container) -> None:
    fake_b = AsyncDependency()
    with container.override({AsyncDependency: fake_b}):

        @inject_from_container(container)
        def sync_func_override(b: Injected[AsyncDependency]) -> AsyncDependency:
            return b

        assert sync_func_override() is fake_b


@injectable
class SingletonService:
    pass


@injectable(lifetime="scoped")
class ScopedService:
    pass


@injectable(lifetime="scoped")
class ScopedService2:
    pass


def test_mixed_lifetime_injection_optimizes_correctly_singleton_first() -> None:
    container = create_sync_container(injectables=[SingletonService, ScopedService, ScopedService2])

    @inject_from_container(container)
    def target(
        s: Injected[SingletonService], sc: Injected[ScopedService], ss2: Injected[ScopedService2]
    ) -> tuple[SingletonService, ScopedService, ScopedService2]:
        return s, sc, ss2

    s, sc, ss2 = target()
    assert s is container.get(SingletonService)
    assert isinstance(sc, ScopedService)
    assert isinstance(ss2, ScopedService2)


def test_mixed_lifetime_injection_optimizes_correctly_scoped_first() -> None:
    container = create_sync_container(injectables=[SingletonService, ScopedService])

    @inject_from_container(container)
    def target(sc: Injected[ScopedService], s: Injected[SingletonService]) -> tuple[SingletonService, ScopedService]:
        return s, sc

    s, sc = target()
    assert s is container.get(SingletonService)
    assert isinstance(sc, ScopedService)


def test_unknown_annotated_dependency_with_default_uses_python_default() -> None:
    class Missing: ...

    container = wireup.create_sync_container()

    @inject_from_container(container)
    def target(missing: Injected[Missing] = "fallback"):  # type: ignore[assignment]
        return missing

    assert target() == "fallback"


def test_unknown_config_dependency_with_default_uses_python_default() -> None:
    container = wireup.create_sync_container()

    @inject_from_container(container)
    def target(value: Annotated[str, Inject(config="missing")] = "fallback") -> str:
        return value

    assert target() == "fallback"


def test_unchecked_unknown_dependency_with_default_uses_python_default() -> None:
    class Missing: ...

    container = wireup.create_sync_container()

    with container.enter_scope() as scope:

        @inject_from_container_unchecked(lambda: scope)
        def target(missing: Injected[Missing] = "fallback"):  # type: ignore[assignment]
            return missing

        assert target() == "fallback"


def test_unchecked_unknown_config_dependency_with_default_uses_python_default() -> None:
    container = wireup.create_sync_container()

    with container.enter_scope() as scope:

        @inject_from_container_unchecked(lambda: scope)
        def target(value: Annotated[str, Inject(config="missing")] = "fallback") -> str:
            return value

        assert target() == "fallback"


async def test_unchecked_unknown_defaults_in_async_target_use_python_defaults() -> None:
    class Missing: ...

    container = wireup.create_async_container()

    async with container.enter_scope() as scope:

        @inject_from_container_unchecked(lambda: scope)
        async def target(
            missing: Injected[Missing] = "fallback",  # type: ignore[assignment]
            value: Annotated[str, Inject(config="missing")] = "config_fallback",
        ) -> tuple[object, str]:
            return missing, value

        assert await target() == ("fallback", "config_fallback")


def test_unchecked_known_dependency_and_config_with_defaults_are_injected() -> None:
    @injectable
    class Known: ...

    container = wireup.create_sync_container(injectables=[Known], config={"known": "configured"})

    with container.enter_scope() as scope:

        @inject_from_container_unchecked(lambda: scope)
        def target(
            known: Injected[Known] = "fallback",  # type: ignore[assignment]
            config: Annotated[str, Inject(config="known")] = "config_fallback",
        ) -> tuple[object, str]:
            return known, config

        result_known, result_config = target()
        assert isinstance(result_known, Known)
        assert result_config == "configured"
