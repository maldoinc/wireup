# :simple-aiohttp: AIOHTTP Integration

Dependency injection for AIOHTTP is available in the `wireup.integration.aiohttp` module.

<div class="grid cards annotate" markdown>

- :material-cog-refresh:{ .lg .middle } __Automatic Dependency Management__

    ______________________________________________________________________

    Inject dependencies in routes and automatically manage container lifecycle.

- :material-web-check:{ .lg .middle } __Request Objects__

    ______________________________________________________________________

    Use request and websocket objects in Wireup dependencies.

- :material-clock-fast:{ .lg .middle } __Zero Runtime Overhead__

    ______________________________________________________________________

    Inject dependencies with __zero__ runtime overhead in Class-Based Handlers.

    [:octicons-arrow-right-24: Learn more](class_based_handlers.md)

- :material-share-circle:{ .lg .middle } __Shared business logic__

    ______________________________________________________________________

    Wireup is framework-agnostic. Share the service layer between web applications and other interfaces, such as a CLI.

</div>

### Initialize the integration

First, [create an async container](../../container.md).

```python
container = wireup.create_async_container(
    injectables=[services], config={"db_dsn": os.environ.get("APP_DB_DSN")}
)
```

Then initialize the integration:

```python
wireup.integration.aiohttp.setup(container, app)
```

### Inject in AIOHTTP handlers

To inject dependencies, add the type to the handler's signature and annotate with `Injected[T]` or
`Annotated[T, Inject(...)]`.

=== "Function Handlers"

    ```python title="Function Handler" hl_lines="3"
    async def get_users(
        request: web.Request,
        user_repository: Injected[UserRepository],
    ) -> web.Response: ...
    ```

=== "Class-Based Views"

    In Class-based views dependencies must be declared in the init method.

    ```python title="Class Based View" hl_lines="5"
    class UsersView(web.View):
        def __init__(
            self,
            request: web.Request,
            user_repository: Injected[UserRepository],
        ) -> None:
            super().__init__(request)
            self.user_repository = user_repository

        async def get(self) -> web.Response: ...
    ```

### Inject AIOHTTP request

To be able to inject `web.Request`, include the `wireup.integration.aiohttp` module in the `injectables` parameter when
creating the container.

```python hl_lines="2"
container = wireup.create_async_container(
    injectables=[services, wireup.integration.aiohttp],
    config={"db_dsn": os.environ.get("APP_DB_DSN")},
)
```

### Accessing the Container

If you need to access the Wireup container directly, use the following functions:

```python
from wireup.integration.aiohttp import get_app_container, get_request_container

# Get application-wide container.
app_container: AsyncContainer = get_app_container(app)

# Get request-scoped container.
# This is what is currently injecting services on the active request.
request_container: ScopedAsyncContainer = get_request_container()
```

### Container Availability and `middleware_mode`

`get_app_container(app)` is always available.

`get_request_container()` is available only when `middleware_mode=True`. In AIOHTTP integration this is the default
behavior:

```python
wireup.integration.aiohttp.setup(container, app, middleware_mode=True)  # default
```

This mode adds AIOHTTP middleware so the request-scoped container is available everywhere in request lifecycle code (for
example decorators and custom middleware), not just in Wireup-injected handlers. All normal Wireup handler injection
keeps working either way.

If you do not need `get_request_container()`, disable it for lower request-path overhead:

```python
wireup.integration.aiohttp.setup(container, app, middleware_mode=False)
```

With `middleware_mode=False`, Wireup still injects dependencies in handlers, including `web.Request` when
`wireup.integration.aiohttp` is included in `injectables`, but `get_request_container()` is not available.

Use `middleware_mode=True` when you need to access the request-scoped Wireup container from places where Wireup is not
injecting directly (for example AIOHTTP middleware or custom decorator paths).

### Testing

For general testing tips with Wireup refer to the [test docs](../../testing.md). With the AIOHTTP integration, you can
override dependencies in the container as follows.

```python title="test_thing.py" hl_lines="9 10 11 12"
from wireup.integration.aiohttp import get_app_container


def test_override(aiohttp_client):
    class DummyGreeter(GreeterService):
        def greet(self, name: str) -> str:
            return f"Hi, {name}"

    container = get_app_container(app)

    with container.override({GreeterService: DummyGreeter()}):
        res = aiohttp_client.get("/greet?name=Test")
```

See
[AIOHTTP integration tests](https://github.com/maldoinc/wireup/blob/master/test/integration/aiohttp/test_aiohttp_integration.py)
for more examples.

### Lifecycle Management

The integration automatically manages the container lifecycle. It hooks into AIOHTTP's `on_cleanup` signal to ensure the
container is properly closed and resources are released when the application stops.

Set `close_on_shutdown=False` when the container lifecycle is managed externally or shared with other applications:

```python
wireup.integration.aiohttp.setup(container, app, close_on_shutdown=False)
```

### Routes and type checker

If you're using a type checker, then you may notice it showing type errors when adding dependencies to aio handlers.
This is because the signature as defined in aiohttp only allows for `web.Request` in the signature.

To address this, you can decorate the handler with `@wireup.integration.aiohttp.route`. This decorator is a no-op at
runtime but provides the necessary type hints to satisfy type checkers.

```python hl_lines="5 8"
from wireup.integration.aiohttp import route


@router.get("/users")
@route
async def users_list(
    request: web.Request,
    user_repository: Injected[UserRepository],
) -> web.Response:
    pass
```

### Dependency Validation

The aiohttp integration validates handlers during app startup.
Missing dependencies and config values fail before requests are served.

See [What Wireup Validates](../../what_wireup_validates.md) for the full rules.

### API Reference

- [aiohttp_integration](../../class/aiohttp_integration.md)
