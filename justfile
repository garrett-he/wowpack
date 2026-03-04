@_default:
    just --list --unsorted

# Install dependencies and pre-commit hooks
install:
    uv sync --extra dev
    uv run pre-commit install

# Run checkers
check:
    uv run ruff check src tests
    uv run ruff format --check src tests
    uv run pyrefly check
    uv run pyproject-fmt --check pyproject.toml
    uv run rumdl check .

# Run formatters
format:
    uv run ruff format src tests
    uv run pyproject-fmt pyproject.toml
    uv run rumdl check --fix .

# Run tests
test:
    uv run pytest

# Run continuous integration
ci:
    just check
    just test

# Build the project
build:
    uv build

# Publish the project
publish:
    uv publish


# Build a binary with Nuitka
dist:
    uv run nuitka \
        --onefile \
        --assume-yes-for-downloads \
        --output-dir=dist \
        --output-filename=wowpack \
        src/wowpack/__main__.py
