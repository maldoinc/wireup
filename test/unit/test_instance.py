from dataclasses import dataclass
from typing import Annotated

import pytest
import wireup
from wireup import Inject, create_sync_container, injectable, instance
from wireup.errors import AsTypeMismatchError, DuplicateServiceRegistrationError, WireupError


def test_instance_registration():
    class DbConnection:
        pass

    @injectable
    class Repository:
        def __init__(self, db_conn: DbConnection):
            self.db_conn = db_conn

    db = DbConnection()
    container = create_sync_container(injectables=[instance(db, as_type=DbConnection), Repository])
    assert container.get(DbConnection) is db
    assert container.get(DbConnection) is container.get(DbConnection)

    repo = container.get(Repository)
    assert repo.db_conn is db


def test_instance_registration_with_qualifier():
    class DbConnection:
        pass

    @injectable
    class Service:
        def __init__(
            self,
            write_db: Annotated[DbConnection, Inject(qualifier="write")],
            read_db: Annotated[DbConnection, Inject(qualifier="read")],
        ):
            self.write_db = write_db
            self.read_db = read_db

    primary = DbConnection()
    replica = DbConnection()

    container = create_sync_container(
        injectables=[
            instance(primary, as_type=DbConnection, qualifier="write"),
            instance(replica, as_type=DbConnection, qualifier="read"),
            Service,
        ]
    )

    assert container.get(DbConnection, qualifier="write") is primary
    assert container.get(DbConnection, qualifier="read") is replica

    svc = container.get(Service)

    assert svc.write_db is primary
    assert svc.read_db is replica


def test_duplicate_registration_fails():
    obj = object()
    with pytest.raises(DuplicateServiceRegistrationError):
        create_sync_container(
            injectables=[
                instance(obj, as_type=object),
                instance(obj, as_type=object),
            ]
        )


def test_instance_registration_type_mismatch_fails():
    class A:
        pass

    class B:
        pass

    with pytest.raises(AsTypeMismatchError):
        create_sync_container(injectables=[instance(A(), as_type=B)])


class Context: ...


@injectable(lifetime="scoped")
@dataclass
class DependsOnContext:
    ctx: Context


def test_provided_in_scope_uses_provided_value():
    container = create_sync_container(injectables=[wireup.provided_in_scope(Context), DependsOnContext])
    provided_ctx = Context()

    with container.enter_scope({Context: provided_ctx}) as scope:
        assert isinstance(scope.get(DependsOnContext).ctx, Context)
        assert scope.get(DependsOnContext).ctx is provided_ctx


def test_provided_in_scope_uses_provided_value_qualified():
    @injectable(lifetime="scoped")
    @dataclass
    class DependsOnFooQualifiedContext:
        ctx: Annotated[Context, Inject(qualifier="foo")]

    container = create_sync_container(
        injectables=[
            wireup.provided_in_scope(Context, qualifier="foo"),
            DependsOnFooQualifiedContext,
        ]
    )
    provided_ctx = Context()

    with container.enter_scope({wireup.qualified(Context, qualifier="foo"): provided_ctx}) as scope:
        assert isinstance(scope.get(DependsOnFooQualifiedContext).ctx, Context)
        assert scope.get(DependsOnFooQualifiedContext).ctx is provided_ctx


def test_registered_wrong_qualifier_errors():
    with pytest.raises(WireupError, match=f"has an unknown dependency on {Context}"):
        create_sync_container(
            injectables=[
                wireup.provided_in_scope(Context, qualifier="foo"),
                DependsOnContext,
            ]
        )


def test_provided_in_scope_errors_when_not_provided_in_scope():
    container = create_sync_container(injectables=[wireup.provided_in_scope(Context), DependsOnContext])
    with (
        pytest.raises(WireupError, match="was not provided when entering the current scope"),
        container.enter_scope() as scope,
    ):
        scope.get(DependsOnContext)


def test_provided_in_scope_errors_when_not_provided_in_scope_uses_custom_error_message():
    container = create_sync_container(
        injectables=[
            wireup.provided_in_scope(Context, error_message="You forgot to provide this"),
            DependsOnContext,
        ]
    )
    with (
        pytest.raises(WireupError, match="You forgot to provide this"),
        container.enter_scope() as scope,
    ):
        scope.get(DependsOnContext)
