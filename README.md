# Student Homework System application

This directory contains the Flask Web app, CLI, application services, SQLAlchemy repositories, workers, templates, and Alembic migrations. The repository root is the product/documentation entry point; this file is the developer runbook.

## Composition boundary

```
web_app.py / main.py / workers/*
        -> application services (commands and queries)
        -> SqlAlchemyUnitOfWork + RepositoryBundle
        -> PostgreSQL (Alembic head 0009)
```

Entrypoints do not import ORM models, sessions, engines, or legacy persistence stores. Repository modules own SQL and queue locking. A UoW owns one transaction; application commands never call `session.commit()`.

## Run

```powershell
pip install -r requirements.txt
Copy-Item .env.example .env
python web_app.py
```

For a local smoke run, `DATABASE_URL=memory://` uses an in-process SQLAlchemy SQLite test bootstrap; this custom URL is not an Alembic target. PostgreSQL deployments must run `alembic upgrade head` before enabling feature groups; startup only reports readiness and never creates tables. See `../docs/DEPLOYMENT.md` and `../docs/OPERATIONS.md`.

The three process commands are:

```text
gunicorn 'web_app:create_app()' --bind 0.0.0.0:$PORT
python -m workers.mastery_worker
python -m services.wrong_notebook_worker
```

The last command is a compatibility process adapter; business claim/process/fail operations are application services and UoW repositories.

## Tests and checks

```powershell
pytest -q --basetemp .pytest-tmp
python -m compileall application domain infrastructure web workers services
lint-imports
```

The AST guard covers Web, CLI, workers, and worker-like compatibility adapters. Numeric assessment facts are exact `NUMERIC(12,6)` values; migrations `0008` and `0009` are additive to the published `0002` schema (`0009` seeds the `legacy-v1` curriculum used by classic entrypoints).
