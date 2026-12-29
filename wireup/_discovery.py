from __future__ import annotations

import importlib
import inspect
from pathlib import Path
from types import FunctionType, ModuleType
from typing import TYPE_CHECKING, Any

from wireup._annotations import AbstractDeclaration, InjectableDeclaration, find_declaration

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable


def discover_wireup_registrations(
    injectable_modules: Iterable[ModuleType],
) -> tuple[list[AbstractDeclaration], list[InjectableDeclaration]]:
    abstract_registrations: list[AbstractDeclaration] = []
    injectable_registrations: list[InjectableDeclaration] = []

    def _is_wireup_candidate(obj: Any) -> bool:
        # Only inspect user defined functions and classes.
        # This avoids interacting with proxies and things such as flask.g when imported.
        # "from flask import g" would cause an attribute lookup on g outside of app context.
        return isinstance(obj, FunctionType) or inspect.isclass(obj)

    all_targets: dict[Any, AbstractDeclaration | InjectableDeclaration] = {}
    for module in injectable_modules:
        for obj in _find_objects_in_module(module, predicate=_is_wireup_candidate):
            if declaration := find_declaration(obj):
                all_targets[obj] = declaration

    for reg in all_targets.values():
        if isinstance(reg, InjectableDeclaration):
            injectable_registrations.append(reg)
        elif isinstance(reg, AbstractDeclaration):
            abstract_registrations.append(reg)

    return abstract_registrations, injectable_registrations


def _find_objects_in_module(module: ModuleType, predicate: Callable[[Any], bool]) -> list[type]:
    classes: dict[type[Any], None] = {}

    def _module_get_objects(m: ModuleType) -> list[type]:
        # inspect.getmembers sorts by name (via dir()), which reads as an
        # arbitrary reshuffle once "seen order" is the contract this file
        # exists to keep. A module's own __dict__ is insertion-ordered by
        # the interpreter as it executes the file top to bottom, so this
        # is declaration order for free, with no separate tracking needed.
        return [obj for obj in vars(m).values() if predicate(obj)]

    def _find_in_path(path: Path, parent_module_name: str) -> None:
        for file in sorted(path.iterdir()):
            if file.name == "__pycache__":
                continue

            full_path = path / file

            if Path.is_dir(full_path):
                sub_module_name = f"{parent_module_name}.{file.name}"
                _find_in_path(full_path, sub_module_name)
            elif file.name.endswith(".py"):
                full_module_name = (
                    parent_module_name if file.name == "__init__.py" else f"{parent_module_name}.{file.name[:-3]}"
                )
                sub_module = importlib.import_module(full_module_name)
                classes.update(dict.fromkeys(_module_get_objects(sub_module)))

    if f := module.__file__:
        if f.endswith("__init__.py"):
            _find_in_path(Path(f).parent, module.__name__)
        else:
            classes.update(dict.fromkeys(_module_get_objects(module)))

    return list(classes)
