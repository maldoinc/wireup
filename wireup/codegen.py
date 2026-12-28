import contextlib
from collections.abc import Iterator

from typing_extensions import Self


class Codegen:
    def __init__(self) -> None:
        self._lines: list[str] = []
        self._indent_level = 0

    def __iadd__(self, code: str) -> Self:
        indentation = "    " * self._indent_level
        self._lines.append(f"{indentation}{code}")
        return self

    @contextlib.contextmanager
    def block(self, line: str) -> Iterator[None]:
        self += line
        self._indent_level += 1
        try:
            yield
        finally:
            self._indent_level -= 1

    def get_source(self) -> str:
        return "\n".join(self._lines) + "\n"
