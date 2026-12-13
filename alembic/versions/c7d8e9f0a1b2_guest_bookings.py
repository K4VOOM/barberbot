"""add guest fields and branch review url

Revision ID: c7d8e9f0a1b2
Revises: b5c6d7e8f9a0
Create Date: 2026-12-13
"""
from alembic import op
import sqlalchemy as sa

revision = "c7d8e9f0a1b2"
down_revision = "b5c6d7e8f9a0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("bookings", "user_id", existing_type=sa.Integer(), nullable=True)
    op.add_column("bookings", sa.Column("guest_name", sa.String(), nullable=True))
    op.add_column("bookings", sa.Column("guest_phone", sa.String(), nullable=True))
    op.add_column("branches", sa.Column("review_url", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("branches", "review_url")
    op.drop_column("bookings", "guest_phone")
    op.drop_column("bookings", "guest_name")
    op.alter_column("bookings", "user_id", existing_type=sa.Integer(), nullable=False)

