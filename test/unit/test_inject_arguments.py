import pytest
from wireup import Inject
from wireup.errors import WireupError


@pytest.mark.parametrize(
    "kwargs",
    [
        {"config": "name", "param": "legacy"},
        {"config": "name", "expr": "${name}"},
        {"config": "name", "qualifier": "named"},
        {"config": "name", "qualifier": None},
        {"param": "legacy", "expr": "${name}"},
        {"param": "legacy", "qualifier": "named"},
        {"expr": "${name}", "qualifier": "named"},
    ],
)
def test_inject_rejects_mutually_exclusive_arguments(kwargs):
    with pytest.raises(WireupError, match="mutually exclusive"):
        Inject(**kwargs)
