import inspect
import re
import typing
from collections.abc import Hashable as AbcHashable
from collections.abc import Mapping as AbcMapping
from collections.abc import Sequence as AbcSequence
from dataclasses import dataclass
from typing import Annotated, Protocol

import pytest
import wireup
from wireup._annotations import Inject, abstract, injectable
from wireup.errors import WireupError
from wireup.ioc import registry_validation
from wireup.ioc.registry import ContainerRegistry
from wireup.ioc.types import Qualifier, get_container_object_id

from test.unit.services.no_annotations.random.random_service import RandomService


def test_dependencies_parameters_exist() -> None:
    @wireup.injectable
    def foo_service(_param: Annotated[str, wireup.Inject(config="foo")]) -> RandomService:
        return RandomService()

    with pytest.raises(
        WireupError,
        match=re.escape(f"Parameter '_param' of {RandomService!r} depends on an unknown Wireup config key 'foo'."),
    ):
        wireup.create_sync_container(injectables=[foo_service])


def test_parameters_exist_checks_expression() -> None:
    @wireup.injectable
    def foo_service(_param: Annotated[str, wireup.Inject(expr="${foo}-${foo}")]) -> RandomService:
        return RandomService()

    with pytest.raises(
        WireupError,
        match=re.escape(
            f"Parameter '_param' of {RandomService!r} "
            "depends on an unknown Wireup config key 'foo' requested in expression '${foo}-${foo}'."
        ),
    ):
        wireup.create_sync_container(injectables=[foo_service])


def test_checks_dependencies_exist() -> None:
    class Foo: ...

    @wireup.injectable
    @dataclass
    class Bar:
        foo: Foo

    with pytest.raises(
        WireupError,
        match=re.escape(f"Parameter 'foo' of {Bar!r} has an unknown dependency on {Foo!r}."),
    ):
        wireup.create_sync_container(injectables=[Bar])


def test_checks_typing_sequence_dependency_uses_helpful_error() -> None:
    class Foo(Protocol): ...

    @wireup.injectable(as_type=Foo)
    class FooImpl:
        pass

    @wireup.injectable
    @dataclass
    class Bar:
        foo: typing.Sequence[Foo]

    with pytest.raises(
        WireupError,
        match=re.escape(
            f"Parameter 'foo' of {Bar!r} uses {typing.Sequence[Foo]!r}, "
            f"but Wireup collection injection requires {AbcSequence[Foo]!r}."
        ),
    ):
        wireup.create_sync_container(injectables=[FooImpl, Bar])


def test_checks_typing_mapping_dependency_uses_helpful_error() -> None:
    class Foo(Protocol): ...

    @wireup.injectable(as_type=Foo)
    class FooImpl:
        pass

    @wireup.injectable
    @dataclass
    class Bar:
        foo: typing.Mapping[str, Foo]

    with pytest.raises(
        WireupError,
        match=re.escape(
            f"Parameter 'foo' of {Bar!r} uses {typing.Mapping[str, Foo]!r}, "
            f"but Wireup collection injection requires {AbcMapping[AbcHashable, Foo]!r}."
        ),
    ):
        wireup.create_sync_container(injectables=[FooImpl, Bar])


def test_lifetimes_match() -> None:
    @wireup.injectable(lifetime="scoped")
    class ScopedService: ...

    @wireup.injectable
    @dataclass
    class SingletonService:
        scoped: ScopedService

    with pytest.raises(
        WireupError,
        match=re.escape(
            f"Parameter 'scoped' of {SingletonService!r} depends on an injectable "
            "with a 'scoped' lifetime which is not supported. Singletons can only depend on other singletons."
        ),
    ):
        wireup.create_sync_container(injectables=[SingletonService, ScopedService])


def test_validates_dependencies_does_not_raise_correct_lifetime_via_interface() -> None:
    @wireup.abstract
    class Foo: ...

    @wireup.injectable
    class FooImpl(Foo): ...

    @dataclass
    @wireup.injectable
    class ServiceB:
        foo: Foo

    wireup.create_sync_container(injectables=[ServiceB, FooImpl, Foo])


def test_validates_dependencies_lifetimes_raises_when_using_interfaces() -> None:
    @wireup.abstract
    class Foo: ...

    @wireup.injectable(lifetime="scoped")
    class FooImpl(Foo): ...

    @dataclass
    @wireup.injectable
    class ServiceB:
        foo: Foo

    with pytest.raises(
        WireupError,
        match=re.escape(
            f"Parameter 'foo' of {ServiceB!r} depends on an injectable "
            "with a 'scoped' lifetime which is not supported. Singletons can only depend on other singletons."
        ),
    ):
        wireup.create_sync_container(injectables=[ServiceB, FooImpl, Foo])


def test_validates_container_raises_when_cyclical_dependencies() -> None:
    class Foo:
        def __init__(self, bar): ...

    class Bar:
        def __init__(self, foo: Foo): ...

    @wireup.injectable
    def make_foo(bar: Annotated[Bar, Inject(qualifier="qualifier_name")]) -> Foo:
        return Foo(bar)

    @wireup.injectable(qualifier="qualifier_name")
    def make_bar(baz: Foo) -> Bar:
        return Bar(baz)

    with pytest.raises(
        WireupError,
        match=re.escape(
            f"Circular dependency detected for {Bar!r} "
            "with qualifier 'qualifier_name' "
            f"(created via {make_bar.__module__}.{make_bar.__name__})"
            f"\n -> {Foo!r} (created via {make_foo.__module__}.{make_foo.__name__})"
            f"\n -> {Bar!r} with qualifier 'qualifier_name' "
            f"(created via {make_bar.__module__}.{make_bar.__name__})"
            " ! Cycle here"
        ),
    ):
        wireup.create_sync_container(injectables=[make_foo, make_bar])


def test_validates_container_raises_when_cycle_goes_through_interface() -> None:
    @wireup.abstract
    class Notifier: ...

    class Alert:
        def __init__(self, notifier: Notifier) -> None:
            self.notifier = notifier

    @wireup.injectable
    def make_alert(notifier: Notifier) -> Alert:
        return Alert(notifier)

    @wireup.injectable
    class EmailNotifier(Notifier):
        def __init__(self, alert: Alert) -> None:
            self.alert = alert

    with pytest.raises(
        WireupError,
        match=re.escape(
            f"Circular dependency detected for {Notifier!r} "
            f"(created via {EmailNotifier.__module__}.{EmailNotifier.__name__})"
            f"\n -> {Alert!r} (created via {make_alert.__module__}.{make_alert.__name__})"
            f"\n -> {Notifier!r} (created via {EmailNotifier.__module__}.{EmailNotifier.__name__})"
            " ! Cycle here"
        ),
    ):
        wireup.create_sync_container(injectables=[Notifier, make_alert, EmailNotifier])


def test_validates_container_does_not_raise_when_no_dependency_cycle() -> None:
    class Foo:
        def __init__(self, bar): ...

    class Bar:
        def __init__(self, foo: Foo): ...

    @wireup.injectable
    def make_foo(bar: Bar) -> Foo:
        return Foo(bar)

    @wireup.injectable
    def make_bar(baz: Annotated[Foo, Inject(qualifier="no_dependency")]) -> Bar:
        return Bar(baz)

    @wireup.injectable(qualifier="no_dependency")
    def make_foo_no_dependency() -> Foo:
        return Foo(None)

    wireup.create_sync_container(injectables=[make_foo, make_bar, make_foo_no_dependency])


@pytest.mark.parametrize("consumer_first", [True, False])
def test_validates_container_skips_unknown_dependency_with_default_regardless_of_registration_order(
    *,
    consumer_first: bool,
) -> None:
    class Unknown: ...

    @wireup.injectable
    class Service:
        def __init__(self, *, unknown: Unknown | None = None) -> None:
            self.unknown = unknown

    @wireup.injectable
    class Consumer:
        def __init__(self, service: Service) -> None:
            self.service = service

    injectables = [Consumer, Service] if consumer_first else [Service, Consumer]
    container = wireup.create_sync_container(injectables=injectables)

    assert container.get(Consumer).service.unknown is None


@pytest.mark.parametrize("consumer_first", [True, False])
def test_validates_container_skips_unknown_dependency_with_default_on_as_type_regardless_of_registration_order(
    *,
    consumer_first: bool,
) -> None:
    class Unknown: ...

    class Port: ...

    @wireup.injectable(as_type=Port)
    class Adapter(Port):
        def __init__(self, *, unknown: Unknown | None = None) -> None:
            self.unknown = unknown

    @wireup.injectable
    class Consumer:
        def __init__(self, port: Port) -> None:
            self.port = port

    injectables = [Consumer, Adapter] if consumer_first else [Adapter, Consumer]
    container = wireup.create_sync_container(injectables=injectables)

    assert container.get(Consumer).port.unknown is None  # type: ignore[attr-defined]


@wireup.abstract
class AbstractMissing: ...


@wireup.abstract
class AbstractNotifier: ...


@wireup.injectable
class EmailNotifierWithUnknownDefault(AbstractNotifier):
    def __init__(self, *, missing: AbstractMissing = None) -> None:  # type: ignore[assignment]
        self.missing = missing


@wireup.injectable
class EmailNotifierWithRequiredUnknown(AbstractNotifier):
    def __init__(self, missing: AbstractMissing) -> None:
        self.missing = missing


@wireup.injectable
class AbstractNotifierConsumer:
    def __init__(self, notifier: AbstractNotifier) -> None:
        self.notifier = notifier


@pytest.mark.parametrize(
    "injectables",
    [
        [AbstractNotifierConsumer, EmailNotifierWithUnknownDefault, AbstractNotifier, AbstractMissing],
        [AbstractMissing, AbstractNotifier, EmailNotifierWithUnknownDefault, AbstractNotifierConsumer],
    ],
    ids=["consumer_first", "implementation_first"],
)
def test_validates_container_skips_unknown_abstract_dependency_with_default_regardless_of_registration_order(
    injectables: list[type],
) -> None:
    container = wireup.create_sync_container(injectables=injectables)

    assert container.get(AbstractNotifierConsumer).notifier.missing is None  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "injectables",
    [
        [AbstractNotifierConsumer, EmailNotifierWithRequiredUnknown, AbstractNotifier, AbstractMissing],
        [AbstractMissing, AbstractNotifier, EmailNotifierWithRequiredUnknown, AbstractNotifierConsumer],
    ],
    ids=["consumer_first", "implementation_first"],
)
def test_validates_container_reports_unknown_abstract_dependency_regardless_of_registration_order(
    injectables: list[type],
) -> None:
    with pytest.raises(
        WireupError,
        match=re.escape(
            f"Parameter 'missing' of {EmailNotifierWithRequiredUnknown!r} "
            f"has an unknown dependency on {AbstractMissing!r}."
        ),
    ):
        wireup.create_sync_container(injectables=injectables)


@pytest.mark.parametrize("consumer_first", [True, False])
def test_validates_container_reports_unknown_dependency_regardless_of_registration_order(
    *,
    consumer_first: bool,
) -> None:
    class Unknown: ...

    @wireup.injectable
    class Service:
        def __init__(self, unknown: Unknown) -> None: ...

    @wireup.injectable
    class Consumer:
        def __init__(self, service: Service) -> None: ...

    injectables = [Consumer, Service] if consumer_first else [Service, Consumer]

    with pytest.raises(
        WireupError,
        match=re.escape(f"Parameter 'unknown' of {Service!r} has an unknown dependency on {Unknown!r}."),
    ):
        wireup.create_sync_container(injectables=injectables)


def test_validates_container_walks_shared_dependencies_once(monkeypatch: pytest.MonkeyPatch) -> None:
    @wireup.injectable
    class Leaf: ...

    @wireup.injectable
    @dataclass
    class Shared:
        leaf: Leaf

    @wireup.injectable
    @dataclass
    class Foo:
        shared: Shared

    @wireup.injectable
    @dataclass
    class Bar:
        shared: Shared

    @wireup.injectable
    @dataclass
    class Baz:
        foo: Foo
        bar: Bar
        shared: Shared

    reached: list[type] = []
    descended: list[type] = []
    walk = registry_validation.assert_valid_resolution_path

    def recording_walk(registry, **kwargs) -> None:
        dependency = kwargs["dependency"]
        reached.append(dependency.klass)
        object_id = get_container_object_id(dependency.klass, dependency.qualifier_value)
        # Dependencies known to be cycle-free return immediately, only record the rest.
        if object_id not in kwargs["known_cycle_free_objects"]:
            descended.append(dependency.klass)
        walk(registry, **kwargs)

    monkeypatch.setattr(registry_validation, "assert_valid_resolution_path", recording_walk)
    wireup.create_sync_container(injectables=[Leaf, Shared, Foo, Bar, Baz])

    assert reached.count(Shared) > 1
    # Every dependency in the graph is walked exactly once no matter how many paths reach it.
    assert descended.count(Shared) == 1
    assert descended.count(Leaf) == 1
    assert descended.count(Foo) == 1
    assert descended.count(Bar) == 1


def test_validates_container_raises_when_cycle_is_behind_a_walked_dependency() -> None:
    class Shared: ...

    class Foo:
        def __init__(self, shared, bar): ...

    class Bar:
        def __init__(self, shared, foo): ...

    @wireup.injectable
    def make_shared() -> Shared:
        return Shared()

    # Walking 'shared' clears it, the cycle behind 'bar' must still be found.
    @wireup.injectable
    def make_foo(shared: Shared, bar: Bar) -> Foo:
        return Foo(shared, bar)

    @wireup.injectable
    def make_bar(shared: Shared, foo: Foo) -> Bar:
        return Bar(shared, foo)

    with pytest.raises(
        WireupError,
        match=re.escape(
            f"Circular dependency detected for {Bar!r} (created via {make_bar.__module__}.{make_bar.__name__})"
            f"\n -> {Foo!r} (created via {make_foo.__module__}.{make_foo.__name__})"
            f"\n -> {Bar!r} (created via {make_bar.__module__}.{make_bar.__name__})"
            " ! Cycle here"
        ),
    ):
        wireup.create_sync_container(injectables=[make_shared, make_foo, make_bar])


def test_validates_container_does_not_reuse_walked_dependencies_between_containers() -> None:
    class Foo:
        def __init__(self, bar): ...

    class Bar:
        def __init__(self, foo): ...

    class Baz:
        def __init__(self, foo): ...

    @wireup.injectable
    def make_foo() -> Foo:
        return Foo(None)

    @wireup.injectable
    def make_baz(foo: Foo) -> Baz:
        return Baz(foo)

    # Foo is walked and recorded cycle-free here, which says nothing about another container's graph.
    wireup.create_sync_container(injectables=[make_foo, make_baz])

    @wireup.injectable
    def make_cyclical_foo(bar: Bar) -> Foo:
        return Foo(bar)

    @wireup.injectable
    def make_bar(foo: Foo) -> Bar:
        return Bar(foo)

    with pytest.raises(
        WireupError,
        match=re.escape(
            f"Circular dependency detected for {Bar!r} (created via {make_bar.__module__}.{make_bar.__name__})"
            f"\n -> {Foo!r} (created via {make_cyclical_foo.__module__}.{make_cyclical_foo.__name__})"
            f"\n -> {Bar!r} (created via {make_bar.__module__}.{make_bar.__name__})"
            " ! Cycle here"
        ),
    ):
        wireup.create_sync_container(injectables=[make_cyclical_foo, make_bar])


def test_async_flag_reaches_every_injectable_behind_a_shared_dependency() -> None:
    class Leaf: ...

    @wireup.injectable
    async def make_leaf() -> Leaf:
        return Leaf()

    @wireup.injectable
    @dataclass
    class Shared:
        leaf: Leaf

    @wireup.injectable
    @dataclass
    class Foo:
        shared: Shared

    @wireup.injectable
    @dataclass
    class Bar:
        shared: Shared

    @wireup.injectable
    @dataclass
    class Baz:
        foo: Foo
        bar: Bar

    @wireup.injectable
    class Unrelated: ...

    container = wireup.create_async_container(injectables=[make_leaf, Shared, Foo, Bar, Baz, Unrelated])
    factories = container._registry.factories

    assert all(factories[get_container_object_id(klass, None)].is_async for klass in (Leaf, Shared, Foo, Bar, Baz))
    assert not factories[get_container_object_id(Unrelated, None)].is_async


def _ladder_of_shared_dependencies(depth: int) -> list[typing.Callable[..., object]]:
    """Two injectables per rung, each depending on both injectables of the rung below."""
    factories: list[typing.Callable[..., object]] = []
    rung_below: list[type] = []
    for rung in range(depth):
        current_rung: list[type] = []
        for side in ("Left", "Right"):
            klass = type(f"{side}{rung}", (), {})

            def factory(klass: type = klass, **_dependencies: object) -> object:
                return klass()

            factory.__signature__ = inspect.Signature(  # type: ignore[attr-defined]
                [
                    inspect.Parameter(f"dependency{index}", inspect.Parameter.KEYWORD_ONLY, annotation=dependency)
                    for index, dependency in enumerate(rung_below)
                ]
            )
            factory.__annotations__ = {"return": klass}
            factories.append(wireup.injectable(factory))
            current_rung.append(klass)
        rung_below = current_rung
    return factories


def test_async_flag_walks_shared_dependencies_once(monkeypatch: pytest.MonkeyPatch) -> None:
    depth = 16
    lookups = 0
    get_implementation = ContainerRegistry.get_implementation

    def counting_get_implementation(self: ContainerRegistry, klass: type, qualifier: Qualifier | None) -> type:
        nonlocal lookups
        lookups += 1
        return get_implementation(self, klass, qualifier)

    monkeypatch.setattr(ContainerRegistry, "get_implementation", counting_get_implementation)
    wireup.create_sync_container(injectables=_ladder_of_shared_dependencies(depth))

    # The ladder has 2**depth paths from its top rung to its bottom one. Walking every path instead of every
    # injectable once took about 800,000 lookups here, against fewer than 1,000 for all of container creation.
    assert lookups < 2**depth


def test_lifetimes_match_factories() -> None:
    class ScopedService: ...

    @wireup.injectable(lifetime="scoped")
    def _scoped_factory() -> ScopedService:
        return ScopedService()

    @dataclass
    class SingletonService:
        scoped: ScopedService

    @wireup.injectable
    def _singleton_factory(scoped: ScopedService) -> SingletonService:
        return SingletonService(scoped)

    with pytest.raises(
        WireupError,
        match=re.escape(
            f"Parameter 'scoped' of {_singleton_factory!r} depends on an "
            "injectable with a 'scoped' lifetime which is not supported. Singletons can only depend "
            "on other singletons."
        ),
    ):
        wireup.create_sync_container(injectables=[_scoped_factory, _singleton_factory])


def test_errors_not_decorated_service() -> None:
    class NotDecorated: ...

    with pytest.raises(
        WireupError,
        match=f"Injectable {NotDecorated} is not decorated with @abstract or @injectable",
    ):
        wireup.create_sync_container(injectables=[NotDecorated])


def test_registers_abstract() -> None:
    @abstract
    class Foo: ...

    @injectable
    class FooImpl(Foo): ...

    container = wireup.create_sync_container(injectables=[Foo, FooImpl])
    assert isinstance(container.get(Foo), FooImpl)


def test_invalid_lifetime_is_rejected() -> None:
    @wireup.injectable(lifetime="request")  # type: ignore[arg-type]
    class InvalidLifetime:
        pass

    with pytest.raises(WireupError, match=r"Invalid lifetime 'request'"):
        wireup.create_sync_container(injectables=[InvalidLifetime])
