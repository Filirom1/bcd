"""Store external catalogue links on bibliographic records.

Revision ID: f1a2b3c4d5e6
Revises: d9e7a4b2c1f0
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "f1a2b3c4d5e6"
down_revision: Union[str, None] = "d9e7a4b2c1f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "bibliographic_record",
        sa.Column("external_links", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("bibliographic_record", "external_links")
