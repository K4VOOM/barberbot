"""Stage 3: align Telegram column names

Revision ID: a1b2c3d4e5f6
Revises: 0d214b5d0c21
"""

from alembic import op

revision = "a1b2c3d4e5f6"
down_revision = "0d214b5d0c21"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    DO $$
    BEGIN
        IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='users' AND column_name='tg_id')
        THEN ALTER TABLE users RENAME COLUMN tg_id TO telegram_id; END IF;

        IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='masters' AND column_name='tg_id')
        THEN ALTER TABLE masters RENAME COLUMN tg_id TO telegram_id; END IF;

        IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='branches' AND column_name='admin_tg_id')
        THEN ALTER TABLE branches RENAME COLUMN admin_tg_id TO admin_telegram_id; END IF;
    END $$;
    """)


def downgrade() -> None:
    op.execute("""
    ALTER TABLE users RENAME COLUMN telegram_id TO tg_id;
    ALTER TABLE masters RENAME COLUMN telegram_id TO tg_id;
    ALTER TABLE branches RENAME COLUMN admin_telegram_id TO admin_tg_id;
    """)

