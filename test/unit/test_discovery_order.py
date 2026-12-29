from collections.abc import Sequence

import wireup
from wireup import injectable

from test.unit.services.collection_scan import greeters


def test_module_scan_collection_injection_has_deterministic_order() -> None:
    container = wireup.create_sync_container(injectables=[greeters])
    result = [g.hi() for g in container.get(Sequence[greeters.Greeter])]

    assert result == ["delta", "beta", "alpha", "gamma"]


def test_module_scan_discovery_order_is_stable_across_repeated_scans() -> None:
    first = [g.hi() for g in wireup.create_sync_container(injectables=[greeters]).get(Sequence[greeters.Greeter])]
    second = [g.hi() for g in wireup.create_sync_container(injectables=[greeters]).get(Sequence[greeters.Greeter])]

    assert second == first


def test_mixed_module_and_explicit_injectables_follow_list_order() -> None:
    class ExplicitFirst(greeters.Greeter):
        def hi(self) -> str:
            return "explicit_first"

    class ExplicitLast(greeters.Greeter):
        def hi(self) -> str:
            return "explicit_last"

    injectable(as_type=greeters.Greeter, qualifier="explicit_first")(ExplicitFirst)
    injectable(as_type=greeters.Greeter, qualifier="explicit_last")(ExplicitLast)

    module_then_explicit = wireup.create_sync_container(injectables=[greeters, ExplicitLast])
    explicit_then_module = wireup.create_sync_container(injectables=[ExplicitFirst, greeters])

    assert [g.hi() for g in module_then_explicit.get(Sequence[greeters.Greeter])] == [
        "delta",
        "beta",
        "alpha",
        "gamma",
        "explicit_last",
    ]
    assert [g.hi() for g in explicit_then_module.get(Sequence[greeters.Greeter])] == [
        "explicit_first",
        "delta",
        "beta",
        "alpha",
        "gamma",
    ]
