"""Alembic entry point. Connects with the app's own settings and models."""

from logging.config import fileConfig

from alembic import context

from app.config import get_settings
from app.db import make_engine
from app.models import Base

if context.config.config_file_name is not None:
    fileConfig(context.config.config_file_name)

# Autogenerate compares this metadata (the models) with the real database.
target_metadata = Base.metadata


def run_migrations() -> None:
    engine = make_engine(get_settings().resolved_database_url())
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


run_migrations()
