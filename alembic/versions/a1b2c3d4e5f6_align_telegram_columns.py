"""Align Telegram column names

Revision ID: a1b2c3d4e5f6
Revises: 0d214b5d0c21
"""

from alembic import op

revision = "a1b2c3d4e5f6"
down_revision = "0d214b5d0c21"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("users", "tg_id", new_column_name="telegram_id")
    op.alter_column("masters", "tg_id", new_column_name="telegram_id")
    op.alter_column("branches", "admin_tg_id", new_column_name="admin_telegram_id")


def downgrade() -> None:
    op.alter_column("branches", "admin_telegram_id", new_column_name="admin_tg_id")
    op.alter_column("masters", "telegram_id", new_column_name="tg_id")
    op.alter_column("users", "telegram_id", new_column_name="tg_id")