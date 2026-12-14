# Questeria Backend

FastAPI backend for Questeria.

## Getting started

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) (Python package manager) and Docker.
2. Install dependencies and git hooks:

   ```sh
   uv run poe setup
   ```

   VS Code runs this automatically when you open the folder (allow automatic tasks when asked).
   In other editors, run it once after cloning.

3. Start the database:

   ```sh
   docker compose up -d
   ```

4. If you don't have a `.env` file, copy `.env.example` to `.env`. Run the migrations and start the dev server:

   ```sh
   uv run --env-file .env alembic upgrade head
   uv run --env-file .env fastapi dev
   ```

   API docs: http://127.0.0.1:8000/docs

## Tests

Run the unit tests:

```sh
uv run python -m unittest quest_sync.tests.test_models quest_sync.tests.test_sync_tokens
```

Run the quest sync integration tests against a **disposable** PostgreSQL database. They create test accounts and clean up their quests after each test. Never point `TEST_DATABASE_URL` at your dev or production database.

```sh
docker compose up -d
docker compose exec -T db createdb -U questeria questeria_sync_test
export TEST_DATABASE_URL='postgresql+psycopg://questeria:questeria@127.0.0.1:5432/questeria_sync_test'
DATABASE_URL="$TEST_DATABASE_URL" uv run alembic upgrade head
uv run python -m unittest quest_sync.tests.test_api
```

Create the test database once. `uv run python -m unittest discover` runs both suites when `TEST_DATABASE_URL` is set and skips the integration tests otherwise. GitHub Actions runs both suites on pull requests and pushes to `main`.

## Code style

Formatting and linting use [Ruff](https://docs.astral.sh/ruff/), configured in `pyproject.toml`.

```sh
uv run ruff format .        # format code
uv run ruff check --fix .   # lint and auto-fix
```

- **VS Code**: formats on save (install the recommended Ruff extension when prompted).
- **Other editors**: enable Ruff integration and format on save in your editor's settings.
- **Pre-commit hook** ([lefthook](https://lefthook.dev/)): blocks commits with unformatted code or lint errors.
- **CI** (GitHub Actions): runs the same checks on every push to `main` and on pull requests.

## Scripts

Run `uv run poe` to list available scripts.
