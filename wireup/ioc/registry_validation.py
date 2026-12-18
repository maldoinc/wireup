from __future__ import annotations

from typing import TYPE_CHECKING, Any

from wireup.errors import (
    UnknownParameterError,
    WireupError,
    try_get_wireup_collection_replacement,
)
from wireup.ioc.type_analysis import analyze_type
from wireup.ioc.types import AnnotatedParameter, ConfigInjectionRequest, get_container_object_id
from wireup.util import format_name, stringify_type

if TYPE_CHECKING:
    from wireup.ioc.registry import ContainerRegistry, InjectableFactory
    from wireup.ioc.types import ContainerObjectIdentifier, Qualifier


def validate_registry(registry: ContainerRegistry) -> None:
    """Assert that all required dependencies exist for this registry instance."""
    # Dependencies are shared between injectables, so the same subtree is reachable via many paths.
    # Remember the ones already known to be cycle-free to avoid walking them again.
    # Only valid for this run as a different registry describes a different graph.
    known_cycle_free_objects: set[ContainerObjectIdentifier] = set()

    for obj_id, injectable_factory in registry.factories.items():
        if isinstance(obj_id, tuple):
            impl, impl_qualifier = obj_id
        else:
            impl, impl_qualifier = obj_id, None
        unknown_dependencies_with_default: list[str] = []

        for name, dependency in registry.dependencies[injectable_factory.factory].items():
            try:
                assert_dependency_exists(
                    parameters=registry.parameters,
                    is_type_with_qualifier_known=registry.is_type_with_qualifier_known,
                    parameter=dependency,
                    target=impl,
                    name=name,
                )
            except WireupError:
                if dependency.has_default_value:
                    unknown_dependencies_with_default.append(name)
                    continue

                raise

            assert_lifetime_valid(
                registry,
                get_container_object_id(impl, impl_qualifier),
                name,
                dependency,
                injectable_factory.factory,
            )
            assert_valid_resolution_path(
                interfaces=registry.interfaces,
                factories=registry.factories,
                dependencies=registry.dependencies,
                dependency=dependency,
                path=[],
                known_cycle_free_objects=known_cycle_free_objects,
            )

        for name in unknown_dependencies_with_default:
            del registry.dependencies[injectable_factory.factory][name]


def assert_lifetime_valid(
    registry: ContainerRegistry,
    object_id: Any,
    parameter_name: str,
    dependency: AnnotatedParameter,
    factory: Any,
) -> None:
    if dependency.is_parameter:
        return

    dependency_lifetime = registry.get_lifetime(dependency.klass, dependency.qualifier_value)

    if registry.lifetime[object_id] == "singleton" and dependency_lifetime != "singleton":
        msg = (
            f"Parameter '{parameter_name}' of {stringify_type(factory)} "
            f"depends on an injectable with a '{dependency_lifetime}' lifetime which is not supported. "
            "Singletons can only depend on other singletons."
        )
        raise WireupError(msg)


def assert_dependency_exists(
    *,
    parameters: Any,
    is_type_with_qualifier_known: Any,
    parameter: AnnotatedParameter,
    target: Any,
    name: str,
) -> None:
    """Assert that a dependency exists in the container for the given annotated parameter."""
    if isinstance(parameter.annotation, ConfigInjectionRequest):
        try:
            parameters.get(parameter.annotation.config_key)
        except UnknownParameterError as e:
            msg = (
                f"Parameter '{name}' of {stringify_type(target)} "
                f"depends on an unknown Wireup config key '{e.parameter_name}'"
                + (
                    ""
                    if isinstance(parameter.annotation.config_key, str)
                    else f" requested in expression '{parameter.annotation.config_key.value}'"
                )
                + "."
            )
            raise WireupError(msg) from e
    elif not is_type_with_qualifier_known(parameter.klass, qualifier=parameter.qualifier_value):
        if suggested_replacement_type := try_get_wireup_collection_replacement(parameter.klass):
            msg = (
                f"Parameter '{name}' of {stringify_type(target)} uses {parameter.klass!r}, "
                f"but Wireup collection injection requires {suggested_replacement_type!r}."
            )
            raise WireupError(msg)

        type_str = format_name(analyze_type(parameter.klass).raw_type, parameter.qualifier_value)
        msg = f"Parameter '{name}' of {stringify_type(target)} has an unknown dependency on {type_str}."
        raise WireupError(msg)


def assert_valid_resolution_path(  # noqa: PLR0913
    *,
    interfaces: dict[type, dict[Qualifier | None, type]],
    factories: dict[Any, InjectableFactory],
    dependencies: dict[Any, dict[str, AnnotatedParameter]],
    dependency: AnnotatedParameter,
    path: list[tuple[AnnotatedParameter, Any]],
    known_cycle_free_objects: set[ContainerObjectIdentifier],
) -> None:
    """Assert that the resolution path for a dependency does not create a cycle."""
    if dependency.is_parameter:
        return

    # Dependencies on an interface resolve to its implementation, so walk the
    # implementation's dependencies too. Skipping interface edges would let a
    # cycle through an interface slip past validation and recurse forever
    # when the registry later walks the graph to compute async flags.
    implementation = interfaces.get(dependency.klass, {}).get(dependency.qualifier_value, dependency.klass)
    object_id = get_container_object_id(implementation, dependency.qualifier_value)

    # A dependency whose subtree came back clean cannot lead to a cycle. Were it part of one,
    # the walk would have come back to it while it was still on the current path.
    if object_id in known_cycle_free_objects:
        return

    dependency_injectable_factory = factories.get(object_id)

    # The walk can reach an injectable before validate_registry has dropped its unknown dependencies with a default,
    # or reported its unknown required ones. Both are handled when that injectable is validated, so skip them here.
    if dependency_injectable_factory is None:
        return

    new_path: list[tuple[AnnotatedParameter, Any]] = [*path, (dependency, dependency_injectable_factory)]

    # The same factory can be reached via an interface and via its implementation
    # class, so compare factories as well as the requested type.
    if any(
        (p.klass == dependency.klass and p.qualifier_value == dependency.qualifier_value)
        or factory is dependency_injectable_factory
        for p, factory in path
    ):

        def stringify_dependency(p: AnnotatedParameter, factory: Any) -> str:
            descriptors = [
                f"created via {factory.factory.__module__}.{factory.factory.__name__}" if factory else None,
            ]
            qualifier_desc = ", ".join([d for d in descriptors if d is not None])
            qualifier_desc = f" ({qualifier_desc})" if qualifier_desc else ""

            return f"{format_name(p.klass, p.qualifier_value)}{qualifier_desc}"

        cycle_path = "\n -> ".join(f"{stringify_dependency(p, factory)}" for p, factory in new_path)
        msg = f"Circular dependency detected for {cycle_path} ! Cycle here"
        raise WireupError(msg)

    for next_dependency in dependencies[dependency_injectable_factory.factory].values():
        assert_valid_resolution_path(
            interfaces=interfaces,
            factories=factories,
            dependencies=dependencies,
            dependency=next_dependency,
            path=new_path,
            known_cycle_free_objects=known_cycle_free_objects,
        )

    known_cycle_free_objects.add(object_id)
