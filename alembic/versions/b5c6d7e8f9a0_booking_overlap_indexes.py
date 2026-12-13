"""Add booking overlap protection and indexes

Revision ID: b5c6d7e8f9a0
Revises: a1b2c3d4e5f6
"""

from alembic import op

revision = "b5c6d7e8f9a0"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.execute("ALTER TABLE bookings DROP CONSTRAINT IF EXISTS no_overlap")
    op.execute("""
        ALTER TABLE bookings ADD CONSTRAINT no_overlap
        EXCLUDE USING gist (
            master_id WITH =,
            tstzrange(starts_at, ends_at) WITH &&
        ) WHERE (status IN ('new', 'confirmed'))
    """)
    op.create_index("ix_bookings_master_starts", "bookings", ["master_id", "starts_at"])
    op.create_index("ix_bookings_user_status", "bookings", ["user_id", "status"])
    op.create_index("ix_bookings_status_starts", "bookings", ["status", "starts_at"])


def downgrade() -> None:
    op.drop_index("ix_bookings_status_starts", table_name="bookings")
    op.drop_index("ix_bookings_user_status", table_name="bookings")
    op.drop_index("ix_bookings_master_starts", table_name="bookings")
    op.execute("ALTER TABLE bookings DROP CONSTRAINT IF EXISTS no_overlap")
    op.execute("""
        ALTER TABLE bookings ADD CONSTRAINT no_overlap
        EXCLUDE USING gist (
            master_id WITH =,
            tstzrange(starts_at, ends_at) WITH &&
        ) WHERE (status IN ('new', 'confirmed', 'done'))
    """)