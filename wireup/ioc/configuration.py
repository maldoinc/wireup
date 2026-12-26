import re
from collections.abc import Mapping
from re import Match
from typing import Any

from wireup.errors import UnknownParameterError, WireupError
from wireup.ioc.types import ConfigurationReference, TemplatedString


class ConfigStore:
    """Config flat key-value store for use with a container.

    Allows storing and retrieving of config. Templated strings can be used to interpolate a string
    referencing other config keys.
    """

    __slots__ = ("__bag", "__cache")

    def __init__(self, values: dict[str, Any] | None = None) -> None:
        self.__bag: dict[str, Any] = {} if values is None else values
        self.__cache: dict[str, str] = {}

    def get(self, value: ConfigurationReference) -> Any:
        """Get the value of a configuration key or expression."""
        return (
            self.__interpolate(value.value) if isinstance(value, TemplatedString) else self.__get_value_from_name(value)
        )

    def __get_value_from_name(self, name: str) -> Any:
        # To not break backwards compatibility, we need to check if there exists
        # a value in baggage that matches the full name first
        if name in self.__bag:
            return self.__bag[name]

        match_parts = name.split(".")
        parent = self.__bag

        for i, part in enumerate(match_parts):
            if part == "":
                msg = (
                    f"Provided config key format is invalid: '{name}'."
                    " Please provide a non-empty config key, or a valid dot-separated path, "
                    f"with non-empty parts."
                )
                raise ValueError(msg)
            parent = self.__get_value_from_name_and_holder(i, match_parts, part, parent)

        return parent

    @classmethod
    def __get_value_from_name_and_holder(cls, index: int, matched_parts: list[str], name: str, holder: Any) -> Any:
        if isinstance(holder, Mapping):
            if name not in holder:
                raise UnknownParameterError(name, parent_path=".".join(matched_parts[:index]))

            return holder[name]

        try:
            return getattr(holder, name)
        except AttributeError as e:
            raise UnknownParameterError(name, parent_path=".".join(matched_parts[:index])) from e

    def __interpolate(self, val: str, seen: tuple[str, ...] = ()) -> str:
        if val in self.__cache:
            return self.__cache[val]

        def replace_param(match: Match[str]) -> str:
            name = match.group(1)
            if name in seen:
                chain = " -> ".join((*seen, name))
                msg = f"Circular config reference detected: {chain}."
                raise WireupError(msg)

            value = self.__get_value_from_name(name)
            # A referenced value may itself contain placeholders (e.g. a base URL
            # built from a host key); resolve those too instead of leaving the
            # inner ${...} in the result.
            if isinstance(value, str) and "${" in value:
                return self.__interpolate(value, (*seen, name))

            return str(value)

        # Accept anything here as we don't impose any rules on dict keys
        res = re.sub(r"\${(.*?)}", replace_param, val, flags=re.DOTALL)
        self.__cache[val] = res

        return res
