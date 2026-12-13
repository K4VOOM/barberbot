"""repair overlap constraint

Revision ID: 683881a35250
Revises: c7d8e9f0a1b2
Create Date: 2026-12-13 23:46:32.978603

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = '683881a35250'
down_revision: Union[str, Sequence[str], None] = 'c7d8e9f0a1b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Normalize the overlap constraint after older migration variants."""
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.execute("ALTER TABLE bookings DROP CONSTRAINT IF EXISTS no_overlap")
    op.execute("""
        ALTER TABLE bookings ADD CONSTRAINT no_overlap
        EXCLUDE USING gist (
            master_id WITH =,
            tstzrange(starts_at, ends_at) WITH &&
        ) WHERE (status IN ('new', 'confirmed'))
    """)


def downgrade() -> None:
    """Restore the same active-status predicate used before this repair."""
    op.execute("ALTER TABLE bookings DROP CONSTRAINT IF EXISTS no_overlap")
    op.execute("""
        ALTER TABLE bookings ADD CONSTRAINT no_overlap
        EXCLUDE USING gist (
            master_id WITH =,
            tstzrange(starts_at, ends_at) WITH &&
        ) WHERE (status IN ('new', 'confirmed'))
    """)