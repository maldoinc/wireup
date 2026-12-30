# Comparison

This comparison covers Wireup 2.14.0 as of December 30, 2026. A link labeled “Docs” means the feature
could not be verified in that project's documentation.

| Task | Wireup | Lagom | Dependency Injector | Punq | Injector |
| --- | --- | --- | --- | --- | --- |
| Construct a service | [`@injectable` and constructor type hints](injectables.md) | [Infer dependencies from `__init__` type hints][lagom] | [Pass providers to a `Factory`][di] | [Register a class or factory][punq] | [Mark the constructor with `@inject`][injector] |
| Create a container | [`create_sync_container()` or `create_async_container()`](container.md) | [`Container()`][lagom] | [Subclass `DeclarativeContainer` and instantiate it][di] | [`punq.Container()`][punq] | [`Injector()`][api] |
| Control reuse | [`singleton` (default), `scoped`, `transient`](lifetimes_and_scopes.md) | [Wrap a definition in `Singleton`][lagom] | [`Factory` and `Singleton` providers][di] | [Transient and singleton scopes][scopes] | [`@singleton` or a custom scope][injector-scopes] |
| Choose an implementation | [Register with `as_type` and select with `Inject(qualifier=...)`](interfaces.md) | [Alias an ABC to a concrete class][lagom] | [Name a provider in a `Provide` marker][wiring] | [Register a factory under a service key][punq] | [Bind an interface with `binder.bind()`][api] |
| Inject a collection | [`Sequence[T]` or `Mapping[Hashable, T]`](interfaces.md#collection-injection) | [Docs][lagom] | [`List` and `Dict` providers][di] | [Docs][punq] | [`multibind()` for lists and dictionaries][api] |
| Load registrations | [Scan packages recursively via `injectables`](container.md) | [Assign definitions to container keys][lagom] | [Declare providers on a container][di] | [Call `register()` for each service][punq] | [Install modules with `binder.install()`][api] |
| Integrate with frameworks | [aiohttp, ASGI, Celery, Click, Django, FastAPI, FastMCP, Flask, Starlette, Typer](integrations/index.md) | [FastAPI and Flask integrations][frameworks] | [Wiring for Django, Flask, FastAPI and others][di] | [Docs][punq] | [Docs][injector] |

## Wireup

For a service that sends notifications, register each channel with `@injectable(as_type=Channel)` and a distinct
qualifier. This replaces the deprecated `@abstract` decorator on the interface. Request
`collections.abc.Sequence[Channel]` to send through every channel in registration order, or use
`Inject(qualifier="email")` to select just email.

## Lagom

With [Lagom][lagom], requesting `container[Notifier]` lets the container follow constructor annotations.
If a channel needs a value it cannot infer, such as an API endpoint, assign a factory to `container[Channel]`.

## Dependency Injector

Define a provider for each channel on a [declarative container][di]. Pass those providers to a `List` provider
to assemble the channels for the notifier. [Wiring][wiring] connects the notifier provider to functions in
selected modules or packages.

## Punq

In [Punq][punq], `container.register(Channel, EmailChannel)` tells the container what to build when a
constructor asks for a channel. To share an existing client, register it with the `instance` argument.

## Injector

An [Injector module][api] can group the application's bindings. For example, use
`binder.multibind(list[Channel], to=[EmailChannel(), SmsChannel()])` to supply both channels to an
`@inject` constructor that requests `list[Channel]`.

[lagom]: https://lagom-di.readthedocs.io/en/latest/
[frameworks]: https://lagom-di.readthedocs.io/en/latest/framework_integrations/
[di]: https://python-dependency-injector.ets-labs.org/
[wiring]: https://python-dependency-injector.ets-labs.org/wiring.html
[punq]: https://punq.readthedocs.io/en/latest/
[scopes]: https://punq.readthedocs.io/en/latest/_modules/punq.html
[injector]: https://injector.readthedocs.io/en/latest/
[api]: https://injector.readthedocs.io/en/latest/api.html
[injector-scopes]: https://injector.readthedocs.io/en/latest/scopes.html
