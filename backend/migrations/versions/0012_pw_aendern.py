"""users.pw_aendern - idempotent"""
from alembic import op

revision, down_revision = "0012", "0011"


def upgrade():
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS pw_aendern boolean NOT NULL DEFAULT false")
