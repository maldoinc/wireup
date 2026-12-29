# Click Integration

Dependency injection for Click is available in the `wireup.integration.click` module.

<div class="grid cards annotate" markdown>

- :material-cog-refresh:{ .lg .middle } __Automatic Dependency Management__

    ______________________________________________________________________

    Inject dependencies in Click commands.

- :material-share-circle:{ .lg .middle } __Shared business logic__

    ______________________________________________________________________

    Wireup is framework-agnostic. Share the service layer between CLIs and other interfaces, such as a web application.

</div>

### Initialize the integration

First, [create a container](../../container.md).

```python
from typing import Annotated
import click
from wireup import Inject, Injected, injectable


@click.group()
def cli():
    pass


container = wireup.create_sync_container(
    injectables=[services], config={"env": "development", "debug": True}
)
```

Then initialize the integration by calling `wireup.integration.click.setup` after adding all commands:

```python
# Initialize the integration.
# Must be called after all commands have been added.
wireup.integration.click.setup(container, cli)
```

### Inject in Click Commands

To inject dependencies, add the type to the command's signature and annotate with `Injected[T]` or
`Annotated[T, Inject(...)]`.

```python title="Click Command"
@cli.command()
def random_number(random: Injected[RandomService]):
    click.echo(f"Your lucky number is: {random.get_random()}")


@cli.command()
def env_info(
    env: Annotated[str, Inject(config="env")],
    debug: Annotated[bool, Inject(config="debug")],
):
    click.echo(f"Environment: {env}")
    click.echo(f"Debug mode: {debug}")
```

### Accessing the Container

To access the Wireup container directly, use the following:

```python
# Get application-wide container
from wireup.integration.click import get_app_container

container = get_app_container(cli)
```

### Testing

Put the complete CLI setup in a factory. It creates the container, the Click group and any nested groups, registers
all commands, and calls `setup` after registration. The factory owns the production config defaults and accepts test
config as data.

```python
import click
import wireup
from typing import Annotated
from wireup import Inject, Injected


def create_cli(config=None) -> click.Group:
    app_config = (
        config if config is not None else {"env": "production", "debug": True}
    )

    @click.group()
    def cli():
        pass

    # Create nested groups here too, then attach them to cli.
    @cli.command()
    def random_number(random: Injected[RandomService]):
        click.echo(f"Your lucky number is: {random.get_random()}")

    @cli.command()
    def env_info(env: Annotated[str, Inject(config="env")]):
        click.echo(f"Environment: {env}")

    container = wireup.create_sync_container(
        injectables=[services], config=app_config
    )
    wireup.integration.click.setup(container, cli)
    return cli


def main() -> None:
    cli = create_cli()
    container = wireup.integration.click.get_app_container(cli)
    try:
        cli()
    finally:
        container.close()
```

Point the production `console_scripts` entry at `main()`. The factory creates the container when `main()` runs,
instead of at module import time, so tests can import the module without setup side effects. Pass test config to the
factory when creating the CLI so it is used to build the container.

Use a fresh CLI and container per test. Close the container at teardown to run generator factory cleanup and release
the container.

```python title="conftest.py"
import pytest
from click.testing import CliRunner
from wireup.integration.click import get_app_container

from myapp.app import create_cli


@pytest.fixture
def cli():
    cli = create_cli(config={"env": "test", "debug": False})
    yield cli
    get_app_container(cli).close()


@pytest.fixture
def container(cli):
    return get_app_container(cli)


@pytest.fixture
def runner():
    return CliRunner()
```

Invoke commands through `CliRunner`. Apply overrides before invoking the runner because overrides only affect future
resolutions.

```python title="test_cli.py"
from unittest.mock import Mock


def test_env_info(cli, runner):
    result = runner.invoke(cli, ["env-info"])

    assert result.exit_code == 0
    assert "Environment: test" in result.output


def test_random_number_with_override(cli, container, runner):
    fake_service = Mock(spec=RandomService)
    fake_service.get_random.return_value = 4
    with container.override({RandomService: fake_service}):
        result = runner.invoke(cli, ["random-number"])

    assert result.exit_code == 0
    assert "Your lucky number is: 4" in result.output
```

Create nested Click groups inside the factory rather than attaching global groups. `setup()` rewrites command
callbacks in place, so a global subgroup shared by multiple factory-created CLIs retains the first container's wiring.
```

### Dependency Validation

`wireup.integration.click.setup(...)` validates command callbacks during setup.
Missing dependencies and config values fail before commands are invoked.

See [What Wireup Validates](../../what_wireup_validates.md) for the full rules.

### API Reference

Visit [API Reference](../../class/click_integration.md) for detailed information about the Click integration module.
