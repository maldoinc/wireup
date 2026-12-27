from typing import Annotated

import pytest
from wireup import Inject, Injected, create_sync_container, inject_from_container, injectable
from wireup._decorators import inject_from_container_unchecked
from wireup.errors import VariadicParameterError

from test.conftest import Container
from test.unit.services.with_annotations.services import Foo


@injectable
class Dependency:
    pass


def test_inject_from_container_rejects_injected_var_positional(container: Container):
    with pytest.raises(VariadicParameterError, match=r"Cannot inject parameter 'args'.*variadic"):

        @inject_from_container(container)
        def target(*args: Injected[Foo]):
            return args


def test_inject_from_container_rejects_injected_var_keyword(container: Container):
    with pytest.raises(VariadicParameterError, match=r"Cannot inject parameter 'kwargs'.*variadic"):

        @inject_from_container(container)
        def target(**kwargs: Injected[Foo]):
            return kwargs


def test_inject_from_container_rejects_injected_config_on_var_positional(container: Container):
    with pytest.raises(VariadicParameterError, match=r"Cannot inject parameter 'args'.*variadic"):

        @inject_from_container(container)
        def target(*args: Annotated[str, Inject(config="env_name")]):
            return args


def test_inject_from_container_rejects_quoted_injected_var_positional(container: Container):
    with pytest.raises(VariadicParameterError, match=r"Cannot inject parameter 'args'.*variadic"):

        @inject_from_container(container)
        def target(*args: "Injected[Foo]"):
            return args


def test_inject_from_container_unchecked_rejects_injected_var_keyword(container: Container):
    with pytest.raises(VariadicParameterError, match=r"Cannot inject parameter 'kwargs'.*variadic"):

        @inject_from_container_unchecked(container.enter_scope)
        def target(**kwargs: Injected[Foo]):
            return kwargs


def test_injectable_factory_rejects_injected_var_positional():
    @injectable
    def make_dependency(*args: Injected[Dependency]) -> Dependency:
        _ = args
        return Dependency()

    with pytest.raises(VariadicParameterError, match=r"Cannot inject parameter 'args'.*variadic"):
        create_sync_container(injectables=[make_dependency])


def test_injectable_class_rejects_injected_var_keyword_in_constructor():
    @injectable
    class Service:
        def __init__(self, **kwargs: Injected[Dependency]) -> None:
            self.kwargs = kwargs

    with pytest.raises(VariadicParameterError, match=r"Cannot inject parameter 'kwargs'.*variadic"):
        create_sync_container(injectables=[Service])


def test_inject_from_container_allows_plain_variadics(container: Container):
    @inject_from_container(container)
    def target(*args: int, foo: Injected[Foo], **kwargs: str):
        return args, foo, kwargs

    result_args, result_foo, result_kwargs = target(1, 2, extra="value")
    assert result_args == (1, 2)
    assert isinstance(result_foo, Foo)
    assert result_kwargs == {"extra": "value"}


def test_injectable_class_allows_plain_variadics():
    @injectable
    class Service:
        def __init__(self, *args: int, **kwargs: str) -> None:
            self.args = args
            self.kwargs = kwargs

    service = create_sync_container(injectables=[Service]).get(Service)
    assert isinstance(service, Service)
