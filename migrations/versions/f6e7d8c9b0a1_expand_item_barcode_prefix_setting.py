"""Allow multiple item barcode prefixes in settings.

Revision ID: f6e7d8c9b0a1
Revises: d0e1f2345678
Create Date: 2026-12-17

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "f6e7d8c9b0a1"
down_revision: Union[str, None] = "d0e1f2345678"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("system_settings") as batch_op:
        batch_op.alter_column(
            "item_barcode_prefix",
            existing_type=sa.String(length=10),
            type_=sa.String(length=255),
            existing_nullable=False,
        )


def downgrade() -> None:
    bind = op.get_bind()
    oversized_prefix = bind.execute(
        sa.text(
            "SELECT item_barcode_prefix FROM system_settings "
            "WHERE length(item_barcode_prefix) > 10 LIMIT 1"
        )
    ).scalar_one_or_none()
    if oversized_prefix is not None:
        raise RuntimeError(
            "Cannot downgrade item_barcode_prefix to 10 characters while a longer "
            "prefix is configured"
        )
    with op.batch_alter_table("system_settings") as batch_op:
        batch_op.alter_column(
            "item_barcode_prefix",
            existing_type=sa.String(length=255),
            type_=sa.String(length=10),
            existing_nullable=False,
        )
