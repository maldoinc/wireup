import re
from collections.abc import AsyncIterator, Iterator
from typing import NewType

import pytest
import wireup
from typing_extensions import Self
from wireup import (
    AsyncContainer,
    Injected,
    ScopedAsyncContainer,
    ScopedSyncContainer,
    SyncContainer,
    inject_from_container,
)
from wireup._annotations import injectable
from wireup.errors import ContainerCloseError, WireupError
from wireup.ioc.types import InjectableLifetime


class AsyncContextManagerResource:
    def __init__(self, cleanup_events: list[str]) -> None:
        self.cleanup_events = cleanup_events
        self.entered = False
        self.exited = False

    async def __aenter__(self) -> Self:
        self.entered = True
        return self

    async def __aexit__(self, *_: object) -> None:
        self.exited = True
        self.cleanup_events.append("resource")


def test_cleans_up_on_exit() -> None:
    _cleanup_performed = False
    Something = NewType("Something", str)

    @injectable
    def some_factory() -> Iterator[Something]:
        yield Something("foo")
        nonlocal _cleanup_performed
        _cleanup_performed = True

    container = wireup.create_sync_container(injectables=[some_factory])

    assert container.get(Something) == Something("foo")
    container.close()
    assert _cleanup_performed


async def test_async_cleans_up_on_exit() -> None:
    _cleanup_performed = False
    Something = NewType("Something", str)

    @injectable
    async def some_factory() -> AsyncIterator[Something]:
        yield Something("foo")
        nonlocal _cleanup_performed
        _cleanup_performed = True

    container = wireup.create_async_container(injectables=[some_factory])

    @inject_from_container(container)
    async def target(smth: Injected[Something]):
        assert smth == Something("foo")

    await target()
    await container.close()
    assert _cleanup_performed


async def test_async_generator_factory_closes_async_context_manager_on_container_close() -> None:
    cleanup_events: list[str] = []

    @injectable
    async def some_factory() -> AsyncIterator[AsyncContextManagerResource]:
        async with AsyncContextManagerResource(cleanup_events) as resource:
            yield resource

    container = wireup.create_async_container(injectables=[some_factory])
    resource = await container.get(AsyncContextManagerResource)

    assert resource.entered
    assert not resource.exited

    await container.close()

    assert resource.exited
    assert cleanup_events == ["resource"]


def test_injects_transient() -> None:
    _cleanups: list[str] = []
    Something = NewType("Something", str)
    SomethingElse = NewType("SomethingElse", str)

    @injectable(lifetime="transient")
    def f1() -> Iterator[Something]:
        yield Something("Something")
        nonlocal _cleanups
        _cleanups.append("f1")

    @injectable(lifetime="transient")
    def f2(something: Something) -> Iterator[SomethingElse]:
        yield SomethingElse(f"{something} else")
        nonlocal _cleanups
        _cleanups.append("f2")

    container = wireup.create_sync_container(injectables=[f1, f2])

    @inject_from_container(container, lambda: scoped)
    def target(_: Injected[SomethingElse]) -> None:
        pass

    with container.enter_scope() as scoped:
        target()

    assert _cleanups == ["f2", "f1"]


async def test_async_injects_transient_sync_depends_on_async_result() -> None:
    _cleanups: list[str] = []
    Something = NewType("Something", str)
    SomethingElse = NewType("SomethingElse", str)

    @injectable(lifetime="transient")
    async def f1() -> AsyncIterator[Something]:
        yield Something("Something")
        nonlocal _cleanups
        _cleanups.append("f1")

    @injectable(lifetime="transient")
    def f2(something: Something) -> Iterator[SomethingElse]:
        yield SomethingElse(f"{something} else")
        nonlocal _cleanups
        _cleanups.append("f2")

    container = wireup.create_async_container(injectables=[f1, f2])

    async with container.enter_scope() as scoped:
        await scoped.get(SomethingElse)
    assert _cleanups == ["f2", "f1"]


@pytest.mark.parametrize("lifetime", ["scoped", "transient"])
async def test_async_generator_factory_closes_async_context_manager_on_scope_exit(
    lifetime: InjectableLifetime,
) -> None:
    cleanup_events: list[str] = []

    @injectable(lifetime=lifetime)
    async def some_factory() -> AsyncIterator[AsyncContextManagerResource]:
        async with AsyncContextManagerResource(cleanup_events) as resource:
            yield resource

    container = wireup.create_async_container(injectables=[some_factory])

    async with container.enter_scope() as scoped:
        resource = await scoped.get(AsyncContextManagerResource)
        assert resource.entered
        assert not resource.exited

    assert resource.exited
    assert cleanup_events == ["resource"]


def test_cleans_up_in_order() -> None:
    _cleanups: list[str] = []
    Something = NewType("Something", str)
    SomethingElse = NewType("SomethingElse", str)

    @injectable
    def f1() -> Iterator[Something]:
        yield Something("Something")
        nonlocal _cleanups
        _cleanups.append("f1")

    @injectable
    def f2(something: Something) -> Iterator[SomethingElse]:
        yield SomethingElse(f"{something} else")
        nonlocal _cleanups
        _cleanups.append("f2")

    container = wireup.create_sync_container(injectables=[f1, f2])

    assert container.get(Something) == Something("Something")
    assert container.get(SomethingElse) == SomethingElse("Something else")
    container.close()
    assert _cleanups == ["f2", "f1"]


def test_sync_raises_when_generating_async() -> None:
    Something = NewType("Something", str)

    @injectable
    async def f1() -> AsyncIterator[Something]:
        yield Something("Something")
        raise ValueError("boom")

    c = wireup.create_sync_container(injectables=[f1])

    @inject_from_container(c)
    def target(_: Injected[Something]) -> None:
        pass

    with pytest.raises(
        WireupError,
        match=re.escape(
            "is an async dependency and it cannot be created in a synchronous context. "
            "Create and use an async container via wireup.create_async_container."
        ),
    ):
        target()


def test_raises_errors() -> None:
    Something = NewType("Something", str)

    @injectable
    def f1() -> Iterator[Something]:
        yield Something("Something")
        raise ValueError("boom")

    c = wireup.create_sync_container(injectables=[f1])

    assert c.get(Something) == Something("Something")
    with pytest.raises(ContainerCloseError) as e:
        c.close()

    assert len(e.value.errors) == 1
    assert isinstance(e.value.errors[0], ValueError)
    assert str(e.value.errors[0]) == "boom"


async def test_raises_errors_async() -> None:
    Something = NewType("Something", str)

    @injectable
    async def f1() -> AsyncIterator[Something]:
        yield Something("Something")
        raise ValueError("boom")

    c = wireup.create_async_container(injectables=[f1])

    assert await c.get(Something) == Something("Something")
    with pytest.raises(ContainerCloseError) as e:
        await c.close()

    assert len(e.value.errors) == 1
    assert isinstance(e.value.errors[0], ValueError)
    assert str(e.value.errors[0]) == "boom"


def test_sync_container_clears_exit_stack_on_close() -> None:
    Something = NewType("Something", str)

    @injectable
    def my_gen() -> Iterator[Something]:
        yield Something("start")

    container = wireup.create_sync_container(injectables=[my_gen])
    container.get(Something)
    assert len(container._global_scope_exit_stack) == 1

    container.close()
    assert len(container._global_scope_exit_stack) == 0

    container.close()


async def test_async_container_clears_exit_stack_on_close() -> None:
    Something = NewType("Something", str)

    @injectable
    async def my_gen() -> AsyncIterator[Something]:
        yield Something("start")

    container = wireup.create_async_container(injectables=[my_gen])

    @inject_from_container(container)
    async def target(val: Injected[Something]) -> None:
        pass

    await target()
    assert len(container._global_scope_exit_stack) == 1
    await container.close()
    assert len(container._global_scope_exit_stack) == 0
    await container.close()


@pytest.mark.parametrize("lifetime", ["scoped", "transient"])
def test_sync_factory_executes_before_and_after_yield(lifetime: InjectableLifetime) -> None:
    execution_order: list[str] = []
    Something = NewType("Something", str)

    @injectable(lifetime=lifetime)
    def sync_factory() -> Iterator[Something]:
        execution_order.append("before_yield")
        yield Something(f"sync_{lifetime}_value")
        execution_order.append("after_yield")

    container = wireup.create_sync_container(injectables=[sync_factory])

    with container.enter_scope() as scoped:
        assert scoped.get(Something) == Something(f"sync_{lifetime}_value")
        assert execution_order == ["before_yield"]
        execution_order.clear()

    assert execution_order == ["after_yield"]


@pytest.mark.parametrize("lifetime", ["scoped", "transient"])
async def test_async_factory_executes_before_and_after_yield(lifetime: InjectableLifetime) -> None:
    execution_order: list[str] = []
    Something = NewType("Something", str)

    @injectable(lifetime=lifetime)
    async def async_factory() -> AsyncIterator[Something]:
        execution_order.append("before_yield")
        yield Something(f"async_{lifetime}_value")
        execution_order.append("after_yield")

    container = wireup.create_async_container(injectables=[async_factory])

    async with container.enter_scope() as scoped:
        assert await scoped.get(Something) == Something(f"async_{lifetime}_value")
        assert execution_order == ["before_yield"]
        execution_order.clear()

    assert execution_order == ["after_yield"]


@pytest.mark.parametrize("lifetime", ["singleton", "scoped", "transient"])
def test_sync_generator_factory_teardown_order_with_dynamic_dependency(lifetime: InjectableLifetime) -> None:
    events: list[str] = []

    class Inner: ...

    class Outer: ...

    @injectable(lifetime=lifetime)
    def inner_factory() -> Iterator[Inner]:
        events.append("enter_inner")
        yield Inner()
        events.append("exit_inner")

    if lifetime == "singleton":

        @injectable(lifetime=lifetime)
        def outer_factory(container: SyncContainer) -> Iterator[Outer]:
            container.get(Inner)
            events.append("enter_outer")
            yield Outer()
            events.append("exit_outer")

        container = wireup.create_sync_container(injectables=[inner_factory, outer_factory])
        container.get(Outer)
        container.close()
    else:

        @injectable(lifetime=lifetime)
        def outer_factory(scope: ScopedSyncContainer) -> Iterator[Outer]:
            scope.get(Inner)
            events.append("enter_outer")
            yield Outer()
            events.append("exit_outer")

        container = wireup.create_sync_container(injectables=[inner_factory, outer_factory])
        with container.enter_scope() as scoped:
            scoped.get(Outer)

    assert events == ["enter_inner", "enter_outer", "exit_outer", "exit_inner"]


@pytest.mark.parametrize("lifetime", ["singleton", "scoped", "transient"])
async def test_async_generator_factory_teardown_order_with_dynamic_dependency(lifetime: InjectableLifetime) -> None:
    events: list[str] = []

    class Inner: ...

    class Outer: ...

    @injectable(lifetime=lifetime)
    async def inner_factory() -> AsyncIterator[Inner]:
        events.append("enter_inner")
        yield Inner()
        events.append("exit_inner")

    if lifetime == "singleton":

        @injectable(lifetime=lifetime)
        async def outer_factory(container: AsyncContainer) -> AsyncIterator[Outer]:
            await container.get(Inner)
            events.append("enter_outer")
            yield Outer()
            events.append("exit_outer")

        container = wireup.create_async_container(injectables=[inner_factory, outer_factory])
        await container.get(Outer)
        await container.close()
    else:

        @injectable(lifetime=lifetime)
        async def outer_factory(scope: ScopedAsyncContainer) -> AsyncIterator[Outer]:
            await scope.get(Inner)
            events.append("enter_outer")
            yield Outer()
            events.append("exit_outer")

        container = wireup.create_async_container(injectables=[inner_factory, outer_factory])
        async with container.enter_scope() as scoped:
            await scoped.get(Outer)

    assert events == ["enter_inner", "enter_outer", "exit_outer", "exit_inner"]


@pytest.mark.parametrize("lifetime", ["singleton", "scoped", "transient"])
def test_sync_generator_factory_failure_before_yield_does_not_leak_exit_stack(lifetime: InjectableLifetime) -> None:
    class Failing: ...

    @injectable(lifetime=lifetime)
    def failing_factory() -> Iterator[Failing]:
        raise RuntimeError("setup failed")
        yield Failing()  # pragma: no cover

    container = wireup.create_sync_container(injectables=[failing_factory])

    if lifetime == "singleton":
        for _ in range(2):
            with pytest.raises(RuntimeError, match="setup failed"):
                container.get(Failing)

        assert container._global_scope_exit_stack == []
    else:
        with container.enter_scope() as scoped:
            for _ in range(2):
                with pytest.raises(RuntimeError, match="setup failed"):
                    scoped.get(Failing)

            assert scoped._current_scope_exit_stack == []


@pytest.mark.parametrize("lifetime", ["singleton", "scoped", "transient"])
async def test_async_generator_factory_failure_before_yield_does_not_leak_exit_stack(
    lifetime: InjectableLifetime,
) -> None:
    class Failing: ...

    @injectable(lifetime=lifetime)
    async def failing_factory() -> AsyncIterator[Failing]:
        raise RuntimeError("setup failed")
        yield Failing()  # pragma: no cover

    container = wireup.create_async_container(injectables=[failing_factory])

    if lifetime == "singleton":
        for _ in range(2):
            with pytest.raises(RuntimeError, match="setup failed"):
                await container.get(Failing)

        assert container._global_scope_exit_stack == []
    else:
        async with container.enter_scope() as scoped:
            for _ in range(2):
                with pytest.raises(RuntimeError, match="setup failed"):
                    await scoped.get(Failing)

            assert scoped._current_scope_exit_stack == []


def test_sync_generator_factory_failure_after_dynamic_dependency_cleans_up_inner() -> None:
    events: list[str] = []

    class Inner: ...

    class Outer: ...

    @injectable(lifetime="scoped")
    def inner_factory() -> Iterator[Inner]:
        events.append("enter_inner")
        yield Inner()
        events.append("exit_inner")

    @injectable(lifetime="scoped")
    def outer_factory(scope: ScopedSyncContainer) -> Iterator[Outer]:
        scope.get(Inner)
        raise RuntimeError("setup failed")
        yield Outer()  # pragma: no cover

    container = wireup.create_sync_container(injectables=[inner_factory, outer_factory])

    with container.enter_scope() as scoped:
        with pytest.raises(RuntimeError, match="setup failed"):
            scoped.get(Outer)

        assert scoped._current_scope_exit_stack is not None
        assert len(scoped._current_scope_exit_stack) == 1

    assert events == ["enter_inner", "exit_inner"]


async def test_async_generator_factory_failure_after_dynamic_dependency_cleans_up_inner() -> None:
    events: list[str] = []

    class Inner: ...

    class Outer: ...

    @injectable(lifetime="scoped")
    async def inner_factory() -> AsyncIterator[Inner]:
        events.append("enter_inner")
        yield Inner()
        events.append("exit_inner")

    @injectable(lifetime="scoped")
    async def outer_factory(scope: ScopedAsyncContainer) -> AsyncIterator[Outer]:
        await scope.get(Inner)
        raise RuntimeError("setup failed")
        yield Outer()  # pragma: no cover

    container = wireup.create_async_container(injectables=[inner_factory, outer_factory])

    async with container.enter_scope() as scoped:
        with pytest.raises(RuntimeError, match="setup failed"):
            await scoped.get(Outer)

        assert scoped._current_scope_exit_stack is not None
        assert len(scoped._current_scope_exit_stack) == 1

    assert events == ["enter_inner", "exit_inner"]
