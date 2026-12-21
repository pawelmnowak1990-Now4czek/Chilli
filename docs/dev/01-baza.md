# Step 1: the database

> A historical note from November 2026. The current instructions: [install.md](../guides/install.md).
> Today changes in `db/schema.sql` reach the database by themselves when the service starts, so there is
> no need to delete volumes (`down -v` removes all saves).

What was built:

- `db/schema.sql`: the `saves` table with pgvector (unchanged except for removing the unneeded `pgcrypto`:
  in Postgres 16 `gen_random_uuid()` is built in).
- `app/db.py`: opening a connection (`db.connect()`) and `db.check()` to see whether the database is alive.
- `/health` now shows the state of the database too: `{"status": "ok", "env": "prod", "db": "ok"}`,
  or `"db": "error"` when the service cannot connect.
- Tests in `tests/test_db.py`: the schema loads, pgvector works, a vector must have 384 dimensions,
  the CHECKs reject unknown values of `source_type`, `status` and `kind`.

## Important: the schema loads only once

`db/schema.sql` is mounted under `/docker-entrypoint-initdb.d/`. Postgres runs these files **only on the
first start with an empty volume** `db_data`. Later changes in the file do not reach an existing database
by themselves. While there is nothing valuable in the database, the simplest way is:

```bash
docker compose down -v      # -v deletes the volumes, i.e. the WHOLE database and the images
docker compose up -d --build
```

Once there are real saves: make the change with a separate `ALTER TABLE` in psql, and update `schema.sql`
so that a new installation gets the same state.

## Running the tests on a Mac

Without Docker: the `pgserver` package installs Postgres 16 with pgvector in `.venv` and starts it for
the duration of the tests.

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt -r requirements-dev.txt
.venv/bin/pytest -q
```

## On the server

After steps 1-6 of `docs/dev/wdrozenie.md`:

```bash
cd /opt/chilli
docker compose exec db psql -U chilli -d chilli -c '\d saves'     # table structure
docker compose exec db psql -U chilli -d chilli -c "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
curl -s http://127.0.0.1:8000/health                               # "db": "ok"
```

To open psql on the server: `docker compose exec db psql -U chilli -d chilli`
(the database port is not published outside the container, and that is good).
