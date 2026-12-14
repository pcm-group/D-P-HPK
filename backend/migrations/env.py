import os
from alembic import context
from sqlalchemy import create_engine
from app.models import Base

with create_engine(os.environ["DATABASE_URL_OWNER"]).connect() as c:
    context.configure(connection=c, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
