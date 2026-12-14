"""locations.owner_user_id (persönlicher Ort Zuhause) - idempotent"""
from alembic import op

revision, down_revision = "0014", "0013"


def upgrade():
    op.execute("ALTER TABLE locations ADD COLUMN IF NOT EXISTS owner_user_id uuid REFERENCES users(id)")
