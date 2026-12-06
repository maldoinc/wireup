from typing import Protocol

import pytest
import wireup

from test.conftest import Container


@wireup.abstract
class Database: ...


@wireup.injectable
class PrimaryDatabase(Database): ...


@wireup.injectable(qualifier="replica")
class ReplicaDatabase(Database): ...


class Unregistered: ...


class Cache(Protocol): ...


@wireup.injectable(as_type=Cache, qualifier="redis")
class RedisCache: ...


@pytest.fixture(params=[wireup.create_sync_container, wireup.create_async_container])
def container(request: pytest.FixtureRequest) -> Container:
    return request.param(injectables=[Database, PrimaryDatabase, ReplicaDatabase, RedisCache])


@pytest.mark.parametrize(
    "typ, qualifier, expected",
    [
        (Database, None, True),
        (Database, "replica", True),
        (PrimaryDatabase, None, True),
        (Cache, "redis", True),
        (RedisCache, "redis", False),
        (Database, "missing", False),
        (PrimaryDatabase, "replica", False),
        (Cache, None, False),
        (Unregistered, None, False),
    ],
)
def test_container_has(container: Container, typ: type, qualifier: str | None, *, expected: bool) -> None:
    assert container.has(typ, qualifier=qualifier) is expected
