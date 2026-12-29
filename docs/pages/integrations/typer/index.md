# :simple-typer: Typer Integration

Dependency injection for Typer is available in the `wireup.integration.typer` module.

### Initialize the integration

First, [create a container](../../container.md), add your Typer commands, and then initialize the integration.

```python
import typer
import wireup

from wireup import Injected

app = typer.Typer()


@app.command()
def random_number(random: Injected[RandomService]) -> None:
    typer.echo(f"Your lucky number is: {random.get_random()}")


container = wireup.create_sync_container(injectables=[RandomService, services])
wireup.integration.typer.setup(container, app)
```

`setup` must be called after all commands (including nested groups) have been added.

### Inject in Typer Commands

Use `Injected[T]` or `Annotated[T, Inject(...)]` in command signatures.

```python
from typing import Annotated
from wireup import Inject


@app.command()
def env_info(
    env: Annotated[str, Inject(config="env")],
    debug: Annotated[bool, Inject(config="debug")],
) -> None:
    typer.echo(f"Environment: {env}")
    typer.echo(f"Debug mode: {debug}")
```

Injected parameters are hidden from CLI help automatically.

### Accessing the Container

```python
from wireup.integration.typer import get_app_container

container = get_app_container(app)
```

### Dependency Validation

`wireup.integration.typer.setup(...)` validates command callbacks during setup.
Missing dependencies and config values fail during setup.

See [What Wireup Validates](../../what_wireup_validates.md) for the full rules.

### Testing

For a testable CLI, put the complete application setup in a factory. The factory creates the container, the Typer
app and any nested apps, registers every command, and calls `setup` after registration. Keep production config defaults
in the factory and accept config values as data so tests can supply their own.

```python title="app.py"
import typer
import wireup
from typing import Annotated
from wireup import Inject, Injected
from wireup.integration.typer import get_app_container


def create_app(config=None) -> typer.Typer:
    app_config = config if config is not None else {"env": "production"}
    app = typer.Typer()
    # Create nested Typer apps here too, then attach them to app.

    @app.command()
    def greet(env: Annotated[str, Inject(config="env")]) -> None:
        typer.echo(f"Environment: {env}")

    @app.command()
    def random_number(random: Injected[RandomService]) -> None:
        typer.echo(f"Your lucky number is: {random.get_random()}")

    container = wireup.create_sync_container(
        injectables=[services], config=app_config
    )
    wireup.integration.typer.setup(container, app)
    return app


def main() -> None:
    app = create_app()
    container = get_app_container(app)
    try:
        app()
    finally:
        container.close()
```

Point the production `console_scripts` entry at `main()`. Building the container in `main()` through the factory,
instead of at import time, keeps the module importable without setup side effects. Pass test config to the factory
when creating the app so it is used to build the container.

Create a fresh app and container for each test, then close the container during fixture teardown to run generator
factory cleanup and release its resources.

```python title="conftest.py"
import pytest
from typer.testing import CliRunner
from wireup.integration.typer import get_app_container

from myapp.app import create_app


@pytest.fixture
def app():
    app = create_app(config={"env": "test"})
    yield app
    get_app_container(app).close()


@pytest.fixture
def container(app):
    return get_app_container(app)


@pytest.fixture
def runner():
    return CliRunner()
```

Invoke commands through the runner. Apply overrides before invoking it, since overrides only affect future
resolutions and the command may resolve its dependencies during invocation.

```python title="test_app.py"
from unittest.mock import Mock


def test_greet(app, runner):
    result = runner.invoke(app, ["greet"])

    assert result.exit_code == 0
    assert "Environment: test" in result.output


def test_greet_with_override(app, container, runner):
    fake_service = Mock(spec=RandomService)
    fake_service.get_random.return_value = 4
    with container.override({RandomService: fake_service}):
        result = runner.invoke(app, ["random-number"])

    assert result.exit_code == 0
    assert "Your lucky number is: 4" in result.output
```

Create nested Typer apps inside the factory rather than attaching global app objects. `setup()` rewrites command
callbacks in place, so a global sub-app shared by multiple factory-created apps retains the first container's wiring.

### API Reference

Visit [API Reference](../../class/typer_integration.md) for detailed information about the Typer integration module.
