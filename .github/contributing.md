# Contributing

## Setup

```bash
git clone https://github.com/maldoinc/wireup.git
cd wireup

python -m venv .venv
source .venv/bin/activate
make install
```

## Development Workflow

```bash
make lint     # Run ruff & mypy checks
make test     # Run unit tests
make format   # Format code
```

### Making Changes

```bash
git checkout -b feature/your-feature-name
# work on the change
make lint test
```

### Commit Conventions

Commits and pull request titles must follow [Conventional Commits](https://www.conventionalcommits.org/):

```
<type>(<scope>)!: <subject>
```

- **Types and scopes**: see `scripts/check-commit-message.sh` for the allowed values. Scope is optional.
- **Subject**: start with a lowercase letter or digit and do not end with a period.
- **Breaking changes**: add `!` after the type/scope or a `BREAKING CHANGE:` footer.

Examples:

```text
feat(fastapi): add close_on_shutdown integration option
fix(validation): detect circular dependencies through interfaces
docs(container): document container.has
refactor(compiler): use block context and iadd
```

`make install` installs the local commit message hook automatically.

PR titles and commits merged to `master` are also checked in CI; PRs are squash-merged, so the PR title is the commit message. The check is enforced on PRs when the `Validate conventional commits` status check is required in the branch ruleset.


## Project Structure

- `wireup/ioc/` - Dependency injection implementation
- `wireup/integration/` - Framework integrations (FastAPI, Django, etc.)
- `test/unit/` - Unit tests
- `test/integration/` - Integration tests
- `docs/` - Docs

## Guidelines

- **Python Support**: Target Python 3.10+ compatibility
- **Dependencies**: No new dependencies without approval
- **Documentation**: Update docs for user-facing changes
- **Testing**: Maintain test coverage for new code
