"""Restore the inventory enrichment batch size migration revision.

Revision ID: b7c8d9e0f1a2
Revises: d9e7a4b2c1f0
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b7c8d9e0f1a2"
down_revision: Union[str, None] = "d9e7a4b2c1f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("system_settings") as batch_op:
        batch_op.add_column(
            sa.Column(
                "inventory_enrichment_batch_size",
                sa.Integer(),
                nullable=False,
                server_default="100",
            )
        )
        batch_op.create_check_constraint(
            "check_inventory_enrichment_batch_size",
            "inventory_enrichment_batch_size BETWEEN 1 AND 1000",
        )


def downgrade() -> None:
    with op.batch_alter_table("system_settings") as batch_op:
        batch_op.drop_constraint("check_inventory_enrichment_batch_size", type_="check")
        batch_op.drop_column("inventory_enrichment_batch_size")
