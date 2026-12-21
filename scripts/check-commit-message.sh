#!/usr/bin/env bash
# Validate one Conventional Commit message.
# This file is the single source of truth for allowed types, scopes, and header rules.

set -euo pipefail

types=(
  build
  chore
  ci
  docs
  feat
  fix
  perf
  refactor
  revert
  style
  test
)

scopes=(
  aiohttp
  annotations
  asgi
  benchmarks
  celery
  click
  compiler
  config
  container
  decorators
  discovery
  django
  errors
  fastapi
  fastmcp
  flask
  override
  registry
  scopes
  starlette
  strawberry
  typer
  util
  validation
)

if [[ $# -gt 1 ]]; then
  echo "usage: $0 [commit-message-file]" >&2
  exit 2
fi

if [[ $# -eq 1 ]]; then
  message="$(git stripspace --strip-comments < "$1")"
  header="${message%%$'\n'*}"

  # Ignore non-authored messages created by Git.
  case "$header" in
    "Merge "* | "fixup! "* | "squash! "* | "amend! "*) exit 0 ;;
  esac
else
  IFS= read -r header || true
fi

if [[ ! "$header" =~ ^([a-z]+)(\(([^()]+)\))?(!)?:\ ([^[:space:]](.*[^[:space:]])?)$ ]]; then
  printf "error: header must match '<type>(<scope>)!: <subject>' (got: %s)\n" "$header" >&2
  exit 1
fi

type="${BASH_REMATCH[1]}"
scope="${BASH_REMATCH[3]:-}"
subject="${BASH_REMATCH[5]}"

if [[ " ${types[*]} " != *" $type "* ]]; then
  printf "error: type '%s' is not allowed (allowed: %s)\n" "$type" "${types[*]}" >&2
  exit 1
fi

if [[ -n "$scope" && " ${scopes[*]} " != *" $scope "* ]]; then
  printf "error: scope '%s' is not allowed (allowed: %s)\n" "$scope" "${scopes[*]}" >&2
  exit 1
fi

if [[ ! "$subject" =~ ^[a-z0-9] ]]; then
  printf "error: subject must start with a lowercase letter or digit (got: %s)\n" "$subject" >&2
  exit 1
fi

if [[ "$subject" == *. ]]; then
  printf "error: subject must not end with a period (got: %s)\n" "$subject" >&2
  exit 1
fi
