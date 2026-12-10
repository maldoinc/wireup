import warnings
from collections.abc import AsyncIterator, Iterator
from unittest.mock import MagicMock

import pytest
import wireup
from wireup import create_sync_container, injectable
from wireup.errors import ContainerCloseError, WireupError
from wireup.ioc.container.async_container import ScopedAsyncContainer, async_container_force_sync_scope
from wireup.ioc.container.sync_container import ScopedSyncContainer
from wireup.ioc.types import InjectableLifetime
from wireup.util import qualified

from test.unit.services.with_annotations.services import TransientService


@injectable
class SingletonService: ...


@injectable(lifetime="scoped")
class ScopedService: ...


def test_scoped_exit_does_not_close_singleton_scopes() -> None:
    singleton_service_factory_exited = False

    @injectable
    def singleton_service_factory() -> Iterator[SingletonService]:
        yield SingletonService()
        nonlocal singleton_service_factory_exited
        singleton_service_factory_exited = True

    c = wireup.create_sync_container(injectables=[singleton_service_factory])

    with c.enter_scope() as scoped:
        scoped.get(SingletonService)

    assert not singleton_service_factory_exited


async def test_scoped_exit_does_not_close_singleton_scopes_async() -> None:
    singleton_service_factory_exited = False

    @injectable
    def singleton_service_factory() -> Iterator[SingletonService]:
        yield SingletonService()
        nonlocal singleton_service_factory_exited
        singleton_service_factory_exited = True

    c = wireup.create_async_container(injectables=[singleton_service_factory])

    async with c.enter_scope() as scoped:
        await scoped.get(SingletonService)

    assert not singleton_service_factory_exited


def test_scoped_container_singleton_in_scope() -> None:
    c = wireup.create_sync_container(injectables=[SingletonService])

    singleton1 = c.get(SingletonService)

    with c.enter_scope() as scoped:
        assert scoped.get(SingletonService) is singleton1


def test_scoped_container_close_does_not_close_singletons() -> None:
    singleton_closed = False

    @injectable
    def singleton_factory() -> Iterator[SingletonService]:
        yield SingletonService()
        nonlocal singleton_closed
        singleton_closed = True

    c = wireup.create_sync_container(injectables=[singleton_factory])
    singleton_before = c.get(SingletonService)

    scoped = c.enter_scope()
    assert scoped.get(SingletonService) is singleton_before
    scoped.close()

    assert c.get(SingletonService) is singleton_before
    assert not singleton_closed


async def test_scoped_async_container_close_does_not_close_singletons() -> None:
    singleton_closed = False

    @injectable
    def singleton_factory() -> Iterator[SingletonService]:
        yield SingletonService()
        nonlocal singleton_closed
        singleton_closed = True

    c = wireup.create_async_container(injectables=[singleton_factory])
    singleton_before = await c.get(SingletonService)

    scoped = c.enter_scope()
    assert await scoped.get(SingletonService) is singleton_before
    await scoped.close()

    assert await c.get(SingletonService) is singleton_before
    assert not singleton_closed


@pytest.mark.parametrize("lifetime", ["scoped", "transient"])
def test_scoped_container_close_with_exception_notifies_factories(lifetime: InjectableLifetime) -> None:
    error = ValueError("boom")
    observed: list[BaseException] = []
    cleanups: list[str] = []

    @injectable(lifetime=lifetime)
    def factory() -> Iterator[ScopedService]:
        try:
            yield ScopedService()
        except ValueError as e:
            observed.append(e)
            raise
        finally:
            cleanups.append(lifetime)

    c = wireup.create_sync_container(injectables=[factory])

    scoped = c.enter_scope()
    scoped.get(ScopedService)
    scoped.close(error)

    assert observed == [error]
    assert cleanups == [lifetime]
    assert scoped._current_scope_exit_stack == []


@pytest.mark.parametrize("lifetime", ["scoped", "transient"])
async def test_scoped_async_container_close_with_exception_notifies_factories(
    lifetime: InjectableLifetime,
) -> None:
    error = ValueError("boom")
    observed: list[BaseException] = []
    cleanups: list[str] = []

    @injectable(lifetime=lifetime)
    async def factory() -> AsyncIterator[ScopedService]:
        try:
            yield ScopedService()
        except ValueError as e:
            observed.append(e)
            raise
        finally:
            cleanups.append(lifetime)

    c = wireup.create_async_container(injectables=[factory])

    scoped = c.enter_scope()
    await scoped.get(ScopedService)
    await scoped.close(error)

    assert observed == [error]
    assert cleanups == [lifetime]
    assert scoped._current_scope_exit_stack == []


def test_scoped_container_close_with_exception_chains_cleanup_errors() -> None:
    error = ValueError("boom")
    teardown_error = RuntimeError("teardown failed")

    @injectable(lifetime="scoped")
    def factory() -> Iterator[ScopedService]:
        try:
            yield ScopedService()
        finally:
            raise teardown_error

    c = wireup.create_sync_container(injectables=[factory])

    scoped = c.enter_scope()
    scoped.get(ScopedService)

    with pytest.raises(ContainerCloseError) as exc_info:
        scoped.close(error)

    assert exc_info.value.__cause__ is error
    assert exc_info.value.errors == [teardown_error]


async def test_scoped_async_container_close_with_exception_chains_cleanup_errors() -> None:
    error = ValueError("boom")
    teardown_error = RuntimeError("teardown failed")

    @injectable(lifetime="scoped")
    async def factory() -> AsyncIterator[ScopedService]:
        try:
            yield ScopedService()
        finally:
            raise teardown_error

    c = wireup.create_async_container(injectables=[factory])

    scoped = c.enter_scope()
    await scoped.get(ScopedService)

    with pytest.raises(ContainerCloseError) as exc_info:
        await scoped.close(error)

    assert exc_info.value.__cause__ is error
    assert exc_info.value.errors == [teardown_error]


def test_does_not_reuse_transient_service() -> None:
    c = wireup.create_sync_container(injectables=[TransientService])

    with c.enter_scope() as scoped:
        assert scoped.get(TransientService) is not scoped.get(TransientService)


def test_scoped_container_reuses_instance_container_get() -> None:
    c = wireup.create_sync_container(injectables=[ScopedService])

    with c.enter_scope() as scoped:
        assert scoped.get(ScopedService) is scoped.get(ScopedService)


def test_scoped_container_multiple_scopes() -> None:
    c = wireup.create_sync_container(injectables=[ScopedService])

    with c.enter_scope() as scoped1, c.enter_scope() as scoped2:
        assert scoped1 is not scoped2
        assert scoped1.get(ScopedService) is scoped1.get(ScopedService)
        assert scoped2.get(ScopedService) is scoped2.get(ScopedService)
        assert scoped1.get(ScopedService) is not scoped2.get(ScopedService)


def test_scoped_container_cleansup_container_get() -> None:
    class SomeService: ...

    done = False

    @injectable(lifetime="transient")
    def factory() -> Iterator[SomeService]:
        yield SomeService()
        nonlocal done
        done = True

    c = wireup.create_sync_container(injectables=[factory])

    with c.enter_scope() as scoped:
        assert scoped.get(SomeService)

    assert done


@injectable
class Database:
    def __init__(self) -> None:
        self.name = "default_db"


@injectable
class UserService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def get_db_name(self) -> str:
        return self.db.name


def test_override_dict():
    @injectable(qualifier="cache")
    def cache_db_factory() -> Database:
        db = Database()
        db.name = "cache"
        return db

    container = create_sync_container(injectables=[Database, UserService, cache_db_factory])

    mock_db = MagicMock()
    mock_cache = MagicMock()

    with container.override({Database: mock_db, qualified(Database, "cache"): mock_cache}):
        assert container.get(Database) is mock_db
        assert container.get(Database, qualifier="cache") is mock_cache


def test_empty_dict_override():
    container = create_sync_container(injectables=[Database, UserService])

    with container.override({}):
        service = container.get(UserService)
        assert service.get_db_name() == "default_db"


def test_dict_override_does_not_warn():
    container = create_sync_container(injectables=[Database, UserService])

    with warnings.catch_warnings(record=True) as recorded:
        warnings.simplefilter("always")
        with container.override({Database: MagicMock()}):
            pass

    assert recorded == []


def test_scoped_qualifiers_do_not_collide_on_hash() -> None:
    @injectable(lifetime="scoped", qualifier=-2)
    def make_b1() -> int:
        return 666

    @injectable(lifetime="scoped", qualifier=-1)
    def make_b2() -> int:
        return 42

    c = wireup.create_sync_container(injectables=[make_b1, make_b2])

    with c.enter_scope() as scoped:
        assert scoped.get(int, qualifier=-1) == 42
        assert scoped.get(int, qualifier=-2) == 666


@pytest.mark.parametrize("qualifier", [0, False], ids=["zero", "false"])
def test_scoped_falsy_qualifier_is_distinct_from_none(qualifier: int) -> None:
    @injectable(lifetime="scoped")
    def make_default() -> int:
        return 11

    @injectable(lifetime="scoped", qualifier=qualifier)
    def make_qualified() -> int:
        return 22

    c = wireup.create_sync_container(injectables=[make_default, make_qualified])

    with c.enter_scope() as scoped:
        assert scoped.get(int) == 11
        assert scoped.get(int, qualifier=qualifier) == 22


@pytest.mark.parametrize("qualifier", [0, False], ids=["zero", "false"])
async def test_scoped_falsy_qualifier_is_distinct_from_none_async(qualifier: int) -> None:
    @injectable(lifetime="scoped")
    def make_default() -> int:
        return 11

    @injectable(lifetime="scoped", qualifier=qualifier)
    def make_qualified() -> int:
        return 22

    c = wireup.create_async_container(injectables=[make_default, make_qualified])

    async with c.enter_scope() as scoped:
        assert await scoped.get(int) == 11
        assert await scoped.get(int, qualifier=qualifier) == 22


def test_enter_scope_uses_provided_instances() -> None:
    c = wireup.create_sync_container(injectables=[ScopedService])
    seeded = ScopedService()

    with c.enter_scope({ScopedService: seeded}) as scoped:
        assert scoped.get(ScopedService) is seeded


async def test_enter_scope_uses_provided_instances_async() -> None:
    c = wireup.create_async_container(injectables=[ScopedService])
    seeded = ScopedService()

    async with c.enter_scope({ScopedService: seeded}) as scoped:
        assert await scoped.get(ScopedService) is seeded


def test_enter_scope_uses_provided_instances_with_qualified_helper() -> None:
    @injectable(lifetime="scoped", qualifier="readonly")
    def make_scoped_value() -> int:
        return 42

    c = wireup.create_sync_container(injectables=[make_scoped_value])
    seeded = 999

    with c.enter_scope({wireup.qualified(int, "readonly"): seeded}) as scoped:
        assert scoped.get(int, qualifier="readonly") == seeded


def test_enter_scope_uses_provided_instances_for_qualified_interface_registration() -> None:
    class Cache:
        def __init__(self, label: str) -> None:
            self.label = label

    @injectable(as_type=Cache, lifetime="scoped", qualifier="redis")
    class RedisCache(Cache):
        def __init__(self) -> None:
            super().__init__("created-by-container")

    c = wireup.create_sync_container(injectables=[RedisCache])
    seeded = Cache("provided-by-user")

    with c.enter_scope({wireup.qualified(Cache, "redis"): seeded}) as scoped:
        resolved = scoped.get(Cache, qualifier="redis")

    assert resolved is seeded


def test_scoped_container_gets_itself() -> None:
    c = wireup.create_sync_container()

    with c.enter_scope() as scoped:
        assert scoped.get(ScopedSyncContainer) is scoped


async def test_scoped_container_gets_itself_async() -> None:
    c = wireup.create_async_container()

    async with c.enter_scope() as scoped:
        assert await scoped.get(ScopedAsyncContainer) is scoped


@pytest.mark.parametrize("concurrent_scoped_access", [False, True])
def test_scoped_self_injection_without_caching(*, concurrent_scoped_access: bool) -> None:
    @injectable(lifetime="transient")
    def scope_identity(scope: ScopedSyncContainer) -> int:
        return id(scope)

    c = wireup.create_sync_container(injectables=[scope_identity], concurrent_scoped_access=concurrent_scoped_access)

    with pytest.raises(WireupError, match="Scope mismatch"):
        c.get(ScopedSyncContainer)

    with c.enter_scope() as first, c.enter_scope() as second:
        assert first.get(ScopedSyncContainer) is first
        assert second.get(ScopedSyncContainer) is second
        assert first.get(int) == id(first)
        assert second.get(int) == id(second)

        with c.override({ScopedSyncContainer: second}):
            assert first.get(ScopedSyncContainer) is second
            assert first.get(int) == id(second)

        assert first.get(ScopedSyncContainer) is first
        assert first.get(int) == id(first)
        assert first._current_scope_objects == {}
        assert second._current_scope_objects == {}


@pytest.mark.parametrize("concurrent_scoped_access", [False, True])
async def test_scoped_self_injection_without_caching_async(*, concurrent_scoped_access: bool) -> None:
    @injectable(lifetime="transient")
    def scope_identity(scope: ScopedAsyncContainer) -> int:
        return id(scope)

    c = wireup.create_async_container(injectables=[scope_identity], concurrent_scoped_access=concurrent_scoped_access)

    with pytest.raises(WireupError, match="Scope mismatch"):
        await c.get(ScopedAsyncContainer)

    async with c.enter_scope() as first, c.enter_scope() as second:
        assert await first.get(ScopedAsyncContainer) is first
        assert await second.get(ScopedAsyncContainer) is second
        assert await first.get(int) == id(first)
        assert await second.get(int) == id(second)

        with c.override({ScopedAsyncContainer: second}):
            assert await first.get(ScopedAsyncContainer) is second
            assert await first.get(int) == id(second)

        assert await first.get(ScopedAsyncContainer) is first
        assert await first.get(int) == id(first)
        assert first._current_scope_objects == {}
        assert second._current_scope_objects == {}


def test_scoped_self_injection_takes_precedence_over_provided_instance() -> None:
    c = wireup.create_sync_container()
    with c.enter_scope() as other, c.enter_scope({ScopedSyncContainer: other}) as scoped:
        assert scoped.get(ScopedSyncContainer) is scoped


async def test_scoped_self_injection_takes_precedence_over_provided_instance_async() -> None:
    c = wireup.create_async_container()
    async with c.enter_scope() as other, c.enter_scope({ScopedAsyncContainer: other}) as scoped:
        assert await scoped.get(ScopedAsyncContainer) is scoped


async def test_forced_sync_scope_does_not_inject_itself_as_async_scope() -> None:
    c = wireup.create_async_container()
    with async_container_force_sync_scope(c) as scoped:
        assert scoped._current_scope_objects == {}
        with pytest.raises(
            WireupError,
            match="self-injection is not supported when entering a synchronous scope from an async container",
        ):
            scoped.get(ScopedAsyncContainer)

    async with c.enter_scope() as async_scope:
        with async_container_force_sync_scope(c, {ScopedAsyncContainer: async_scope}) as scoped:
            assert scoped.get(ScopedAsyncContainer) is async_scope
