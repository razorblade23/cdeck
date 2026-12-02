from alembic import context
from sqlmodel import SQLModel

import cdeck.board.models  # noqa: F401  (registers tables on the metadata)
import cdeck.workflows.models  # noqa: F401

# The app hands in its own connection (see cdeck.db.run_migrations).
connection = context.config.attributes["connection"]
context.configure(connection=connection, target_metadata=SQLModel.metadata)
with context.begin_transaction():
    context.run_migrations()
