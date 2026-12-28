from functools import wraps

import pytest
import wireup
from wireup import abstract, create_async_container, create_sync_container, injectable
from wireup.errors import WireupError

from test.unit.services.undecorated_subclass import base, child


@pytest.mark.parametrize("create_container", [create_sync_container, create_async_container])
@pytest.mark.parametrize("registration", ["injectables", "services"])
def test_undecorated_subclass_is_rejected(create_container, registration) -> None:
    @injectable
    class Base:
        pass

    class Sub(Base):
        pass

    with pytest.raises(
        WireupError,
        match=f"Injectable {Sub} is not decorated with @abstract or @injectable",
    ):
        if registration == "services":
            with pytest.warns(FutureWarning, match="Services have been renamed to Injectables"):
                create_container(services=[Sub])
        else:
            create_container(injectables=[Sub])


def test_undecorated_subclass_is_not_registered_through_parent() -> None:
    @injectable
    class Base:
        pass

    class Sub(Base):
        pass

    container = create_sync_container(injectables=[Base])

    assert container.has(Base)
    assert not container.has(Sub)


def test_undecorated_subclass_of_abstract_is_rejected() -> None:
    with pytest.warns(FutureWarning, match="Deprecated: Using @abstract"):

        @abstract
        class Base:
            pass

    class Sub(Base):
        pass

    with pytest.raises(
        WireupError,
        match=f"Injectable {Sub} is not decorated with @abstract or @injectable",
    ):
        create_sync_container(injectables=[Sub])


def test_wrapper_with_copied_registration_metadata_is_rejected() -> None:
    class Thing:
        pass

    @injectable
    def original() -> Thing:
        return Thing()

    @wraps(original)
    def wrapped() -> Thing:
        return original()

    with pytest.raises(
        WireupError,
        match=f"Injectable {wrapped} is not decorated with @abstract or @injectable",
    ):
        create_sync_container(injectables=[wrapped])


def test_module_scan_ignores_undecorated_subclass_with_inherited_metadata() -> None:
    container = create_sync_container(injectables=[child])

    assert not container.has(base.Base)
    assert not container.has(child.Child)
