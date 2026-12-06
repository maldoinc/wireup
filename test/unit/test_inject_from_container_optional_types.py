from dataclasses import dataclass
from typing import Annotated, Optional, Union

import pytest
import wireup
from wireup._annotations import Inject, Injected
from wireup.errors import DuplicateServiceRegistrationError


class MaybeThing: ...


@dataclass
class Thing:
    maybe_thing: MaybeThing | None = None


def optional_hint(tp: object) -> object:
    return Optional.__getitem__(tp)


def test_inject_from_container_handles_optionals() -> None:
    def make_maybe_thing() -> MaybeThing | None:
        return None

    def make_thing(maybe_thing: MaybeThing | None) -> Thing:
        return Thing(maybe_thing=maybe_thing)

    container = wireup.create_sync_container(
        injectables=[wireup.injectable(make_maybe_thing), wireup.injectable(make_thing)]
    )

    @wireup.inject_from_container(container)
    def main(
        maybe_thing: Injected[MaybeThing | None],
        maybe_thing_annotated: Annotated[MaybeThing | None, Inject(qualifier=None)],
        maybe_thing_annotated2: Annotated[MaybeThing, Inject(qualifier=None)] | None,
        maybe_thing_annotated3: Annotated[MaybeThing, Inject(qualifier=None)] | None,
        maybe_thing_annotated4: Annotated[MaybeThing | None, Inject(qualifier=None)],
        thing: Injected[Thing],
    ):
        assert maybe_thing is None
        assert maybe_thing_annotated is None
        assert maybe_thing_annotated2 is None
        assert maybe_thing_annotated3 is None
        assert maybe_thing_annotated4 is None
        assert isinstance(thing, Thing)
        assert thing.maybe_thing is None

    main()


def test_getting_optional_service_via_plain_type_emits_deprecation_warning() -> None:
    @wireup.injectable
    class Foo:
        pass

    @wireup.injectable
    def make_foo() -> Foo | None:
        return Foo()

    container = wireup.create_sync_container(injectables=[make_foo])

    with pytest.warns(DeprecationWarning) as record:
        inst = container.get(Foo)

    assert len(record) == 1
    assert "registered as optional" in str(record[0].message)

    assert inst is container.get(optional_hint(Foo))
    assert inst is container.get(Foo | None)


def test_optional_factory_with_qualifier() -> None:
    # https://github.com/maldoinc/wireup/issues/138
    # A factory returning Optional[T] with a qualifier must keep the qualifier
    # so it resolves via container.get(T | None, qualifier=...) without
    # a spurious self-dependency error.
    @wireup.injectable
    class AuthContext:
        pass

    @wireup.injectable
    def require_authentication() -> AuthContext:
        return AuthContext()

    @wireup.injectable(qualifier="optional")
    def maybe_get_authentication() -> AuthContext | None:
        return None

    container = wireup.create_sync_container(
        injectables=[require_authentication, maybe_get_authentication],
    )

    assert isinstance(container.get(AuthContext), AuthContext)
    assert container.get(AuthContext | None, qualifier="optional") is None


def test_registering_optional_and_plain_type_are_distinct() -> None:
    @wireup.injectable
    class Foo:
        pass

    @wireup.injectable
    def make_optional() -> Foo | None:
        return None

    # Optional[T] is keyed as T | None, which is distinct from T, so both can be
    # registered side by side. container.get(T) resolves the plain T registration
    # directly without touching the deprecated Optional[T] fallback.
    container = wireup.create_sync_container(injectables=[make_optional, Foo])

    assert container.get(Foo | None) is None
    assert isinstance(container.get(Foo), Foo)


async def test_getting_qualified_optional_service_via_plain_type_emits_deprecation_warning() -> None:
    # The #138 regression: a qualified Optional[T] factory must keep its qualifier when
    # resolved via the deprecated container.get(T, qualifier=...) path.
    @wireup.injectable
    class Foo:
        pass

    @wireup.injectable(qualifier="primary")
    def make_foo() -> Foo | None:
        return Foo()

    container = wireup.create_async_container(injectables=[make_foo])

    with pytest.warns(DeprecationWarning, match="registered as optional"):
        inst = await container.get(Foo, qualifier="primary")

    assert isinstance(inst, Foo)
    assert inst is await container.get(Foo | None, qualifier="primary")
