import contextlib
from collections.abc import AsyncIterator, Callable, Iterable
from copy import deepcopy
from typing import (
    Any,
)

import fastapi
from fastapi import FastAPI, Request, WebSocket
from fastapi.routing import APIRoute, APIWebSocketRoute
from starlette.routing import BaseRoute
from typing_extensions import Protocol

from wireup import inject_from_container
from wireup._annotations import InjectableDeclaration
from wireup._decorators import inject_from_container_unchecked
from wireup.integration.starlette import (
    WireupAsgiMiddleware,
    WireupTask,
    _expose_wireup_task,
    get_app_container,
    get_request_container,
    request_factory,
    websocket_factory,
)
from wireup.ioc.container.async_container import AsyncContainer
from wireup.ioc.types import AnyCallable
from wireup.ioc.util import (
    get_inject_annotated_parameters,
    hide_annotated_names,
    injection_requires_scope,
    is_wireup_injected,
)

__all__ = [
    "WireupRoute",
    "WireupTask",
    "get_app_container",
    "get_request_container",
    "inject",
    "request_factory",
    "setup",
    "websocket_factory",
]


class _ClassBasedHandlersProtocol(Protocol):
    router: fastapi.APIRouter


class WireupRoute(APIRoute):
    def __init__(self, path: str, endpoint: Callable[..., Any], **kwargs: Any) -> None:
        hide_annotated_names(endpoint)
        super().__init__(path=path, endpoint=endpoint, **kwargs)


def _inject_route_with_connection_context(
    *,
    container: AsyncContainer,
    target: AnyCallable,
    http_connection_param_name: str | None,
    remove_http_connection_from_arguments: bool,
    is_websocket_route: bool,
) -> AnyCallable:
    return inject_from_container(
        container,
        _context_creator={
            (WebSocket if is_websocket_route else Request): f"kwargs.pop('{http_connection_param_name}')"
            if remove_http_connection_from_arguments
            else f"kwargs['{http_connection_param_name}']"
        }
        if http_connection_param_name
        else None,
    )(target)


def _ensure_http_connection_param(route: Any) -> tuple[str, bool]:
    """Ensure FastAPI will pass the active connection and return param name + remove flag."""
    has_connection_param_in_signature = route.dependant.http_connection_param_name is not None
    if not route.dependant.http_connection_param_name:
        route.dependant.http_connection_param_name = "_fastapi_http_connection"

    return route.dependant.http_connection_param_name, not has_connection_param_in_signature


def _walk_routes(routes: Iterable[Any]) -> Iterable[Any]:
    for route in routes:
        if isinstance(route, (APIRoute, APIWebSocketRoute)):
            yield route
        elif hasattr(route, "effective_route_contexts"):
            # _IncludedRouter (FastAPI >= 0.137.0). Effective contexts are yielded lazily
            # or eagerly depending on the FastAPI version, so resolve them through this
            # helper to also cover deferred _APIRouteCandidate entries (FastAPI >= 0.168.5).
            yield from _walk_routes(route.effective_route_contexts())
        elif hasattr(route, "effective_candidates"):
            # Older FastAPI >= 0.137.0 variants without effective_route_contexts.
            yield from _walk_routes(route.effective_candidates())
        elif hasattr(route, "dependant") and route.dependant is not None:
            # HTTP _EffectiveRouteContext (FastAPI >= 0.137.0)
            yield route
        elif hasattr(route, "starlette_route") and isinstance(route.starlette_route, (APIRoute, APIWebSocketRoute)):
            # WebSocket _EffectiveRouteContext (FastAPI >= 0.137.0)
            yield route.starlette_route


def _get_original_route(route: Any) -> APIRoute | APIWebSocketRoute:
    """For ``_EffectiveRouteContext`` objects return the wrapped ``APIRoute``."""
    orr = getattr(route, "original_route", None)
    return orr if isinstance(orr, (APIRoute, APIWebSocketRoute)) else route


def _inject_routes(
    container: AsyncContainer,
    routes: list[BaseRoute],
    *,
    is_using_asgi_middleware: bool,
) -> None:
    for route in _walk_routes(routes):
        if not (route.dependant and route.dependant.call):
            continue

        # Injection wrappers compiled by Wireup set this marker.
        # If present, the route has already been wrapped and should not be wrapped again.
        if is_wireup_injected(route.dependant.call):
            continue

        names_to_inject = get_inject_annotated_parameters(route.dependant.call)
        if not names_to_inject:
            continue

        original_route = _get_original_route(route)

        # When using the asgi middleware, the request context variable is set there.
        # and we can get the scoped container from the request.
        if isinstance(original_route, APIRoute) and is_using_asgi_middleware:
            route.dependant.call = inject_from_container(container, get_request_container)(route.dependant.call)
            continue

        # We now are either in a websocket endpoint or HTTP without middleware_mode.
        # If the endpoint requires a scope, extract request/websocket from it, otherwise just leave it be
        # and inject whatever singletons.
        if injection_requires_scope(names_to_inject, container):
            http_connection_param_name, remove_http_connection_from_arguments = _ensure_http_connection_param(route)
        else:
            http_connection_param_name, remove_http_connection_from_arguments = None, False

        route.dependant.call = _inject_route_with_connection_context(
            container=container,
            target=route.dependant.call,
            http_connection_param_name=http_connection_param_name,
            remove_http_connection_from_arguments=remove_http_connection_from_arguments,
            is_websocket_route=isinstance(original_route, APIWebSocketRoute),
        )


async def _instantiate_class_based_route(
    app: FastAPI,
    container: AsyncContainer,
    cls: type[_ClassBasedHandlersProtocol],
) -> None:
    instance = await container.get(cls)
    cloned_router = deepcopy(cls.router)

    for route in _walk_routes(cloned_router.routes):
        if isinstance(route, (APIRoute, APIWebSocketRoute)):
            route_handler_name = route.endpoint.__name__
            route.endpoint = getattr(instance, route_handler_name)
            route.dependant.call = route.endpoint

    app.include_router(cloned_router)


def _update_lifespan(
    app: FastAPI,
    class_based_routes: Iterable[type[_ClassBasedHandlersProtocol]] | None = None,
    *,
    is_using_asgi_middleware: bool,
    close_on_shutdown: bool,
) -> None:
    old_lifespan = app.router.lifespan_context
    container = get_app_container(app)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[Any]:
        if class_based_routes and not getattr(app.state, "wireup_cbr_initialized", False):
            for cbr in class_based_routes:
                if not container._registry.is_type_with_qualifier_known(cbr, None):
                    container._registry.extend(impls=[InjectableDeclaration(cbr)])

            for cbr in class_based_routes:
                await _instantiate_class_based_route(app, container, cbr)

            app.state.wireup_cbr_initialized = True

        # Inject routes on every lifespan start. This is idempotent and skips callables already wrapped by Wireup.
        _inject_routes(container, app.routes, is_using_asgi_middleware=is_using_asgi_middleware)

        async with old_lifespan(app) as state:
            yield state

        if close_on_shutdown:
            await container.close()

    app.router.lifespan_context = lifespan


def setup(
    container: AsyncContainer,
    app: FastAPI,
    *,
    class_based_handlers: Iterable[type[_ClassBasedHandlersProtocol]] | None = None,
    middleware_mode: bool = False,
    close_on_shutdown: bool = True,
) -> None:
    """Integrate Wireup with FastAPI.

    Setup performs the following:
    * Injects dependencies into HTTP and WebSocket routes.
    * Closes the Wireup container upon app shutdown using the lifespan context (when `close_on_shutdown=True`).

    :param container: An async container created via `wireup.create_async_container`.
    :param app: The FastAPI application to integrate with. Best practice is to call setup after routes are added.
    If setup is called earlier, ensure FastAPI lifespan runs before handling requests (for example, use TestClient as a
    context manager in tests).
    :param class_based_handlers: A list of class-based handlers to register.
    These classes must have a `router` attribute of type `fastapi.APIRouter`.
    Warning: Do not include these with fastapi directly.
    :param middleware_mode: If True, the container is exposed in fastapi middleware.
    Note, for this to work correctly, there should be no more middleware added after the call to this function.
    :param close_on_shutdown: If True, the container is closed when the FastAPI lifespan shuts down.
    Set to False when the container lifecycle is managed externally or shared with mounted applications.

    For more details, visit: https://maldoinc.github.io/wireup/latest/integrations/fastapi/
    """
    app.state.wireup_container = container
    _expose_wireup_task(container)
    if middleware_mode:
        app.add_middleware(WireupAsgiMiddleware, include_websocket=False)
    _update_lifespan(
        app,
        class_based_routes=class_based_handlers,
        is_using_asgi_middleware=middleware_mode,
        close_on_shutdown=close_on_shutdown,
    )
    # Lifespan always runs an injection pass (including routes added after setup).
    # For non-class-based setups we also inject immediately so existing routes are ready without waiting for startup.
    if not class_based_handlers:
        _inject_routes(
            container,
            app.routes,
            is_using_asgi_middleware=middleware_mode,
        )


inject = inject_from_container_unchecked(get_request_container, hide_annotated_names=True)
"""Inject dependencies into request-time FastAPI helpers.

Use this for non-route functions that still run during a request lifecycle, such as
custom decorators, dependency helper functions, and middleware helpers.
"""
