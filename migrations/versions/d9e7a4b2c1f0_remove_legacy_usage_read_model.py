"""Remove the obsolete analytics read model from the business database.

Revision ID: d9e7a4b2c1f0
Revises: d7e8f901a2b3
"""

from typing import Sequence, Union

from alembic import op

revision: str = "d9e7a4b2c1f0"
down_revision: Union[str, None] = "d7e8f901a2b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    connection = op.get_bind()
    if connection.dialect.name != "sqlite":
        return
    triggers = connection.exec_driver_sql(
        "SELECT name FROM sqlite_master "
        "WHERE type='trigger' AND name LIKE 'bcd_usage_stale_%'"
    ).scalars().all()
    for name in triggers:
        quoted_name = name.replace('"', '""')
        connection.exec_driver_sql(f'DROP TRIGGER "{quoted_name}"')

    tables = connection.exec_driver_sql(
        "SELECT name FROM sqlite_master WHERE type='table' AND name IN "
        "('bcd_usage_snapshot_metadata', 'bcd_usage_title_counts', "
        "'bcd_usage_loan_dates', 'bcd_usage_facts')"
    ).scalars().all()
    for name in tables:
        quoted_name = name.replace('"', '""')
        connection.exec_driver_sql(f'DROP TABLE "{quoted_name}"')


def downgrade() -> None:
    # Analytics data is a rebuildable cache and is not restored into the business DB.
    pass
