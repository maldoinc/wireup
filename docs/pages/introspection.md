Wireup provides tools to inspect containers and find dependencies in functions.

## Check whether a type is known to the container

Use `container.has()` to check whether a type is registered, optionally with a qualifier.

```python
import wireup
from wireup import injectable


@injectable
class Database: ...


@injectable(qualifier="replica")
class ReplicaDatabase: ...


class Cache: ...


@injectable(as_type=Cache, qualifier="redis")
class RedisCache: ...


container = wireup.create_sync_container(
    injectables=[Database, ReplicaDatabase, RedisCache]
)

# True because Database is registered with the container.
assert container.has(Database)

# Database is known, but it has no qualifier called "replica".
assert not container.has(Database, qualifier="replica")

# True because ReplicaDatabase is registered with the "replica" qualifier.
assert container.has(ReplicaDatabase, qualifier="replica")

# ReplicaDatabase is registered only with the "replica" qualifier.
assert not container.has(ReplicaDatabase)

# True because RedisCache is registered as_type=Cache with the "redis" qualifier.
assert container.has(Cache, qualifier="redis")

# Cache is registered only through RedisCache with the "redis" qualifier.
assert not container.has(Cache)

# False because RedisCache is registered as_type=Cache, not as RedisCache.
assert not container.has(RedisCache, qualifier="redis")
```
