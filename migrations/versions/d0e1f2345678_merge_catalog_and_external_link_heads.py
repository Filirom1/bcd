"""Configure generic catalog settings and merge migration branches.

Revision ID: d0e1f2345678
Revises: b7c8d9e0f1a2, f1a2b3c4d5e6
Create Date: 2026-12-16

"""

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d0e1f2345678"
down_revision: Union[str, Sequence[str], None] = (
    "b7c8d9e0f1a2",
    "f1a2b3c4d5e6",
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PROVIDERS = {
    "bnf": ("bnf_enabled", "bnf_timeout"),
    "google_books": ("google_books_enabled", "google_books_timeout"),
    "sudoc": ("sudoc_enabled", "sudoc_timeout"),
}
_TIMEOUT_DEFAULTS = {"bnf": 2, "google_books": 2, "sudoc": 3}


def _decode_settings(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError):
            decoded = None
        if isinstance(decoded, dict):
            return decoded
    return {}


def upgrade() -> None:
    """Store catalog settings generically and join the migration branches."""
    op.add_column(
        "system_settings",
        sa.Column(
            "catalog_provider_order",
            sa.Text(),
            nullable=True,
            server_default='["bnf","google_books","sudoc"]',
        ),
    )
    op.add_column(
        "system_settings",
        sa.Column("catalog_provider_settings", sa.Text(), nullable=True),
    )
    op.add_column(
        "system_settings",
        sa.Column("catalog_endpoints", sa.Text(), nullable=True),
    )

    bind = op.get_bind()
    settings = sa.table(
        "system_settings",
        sa.column("id", sa.Integer),
        sa.column("catalog_provider_settings", sa.Text),
        *[
            sa.column(column_name, sa.Boolean if column_name.endswith("enabled") else sa.Integer)
            for columns in _PROVIDERS.values()
            for column_name in columns
        ],
    )
    rows = bind.execute(
        sa.select(
            settings.c.id,
            settings.c.catalog_provider_settings,
            *[
                settings.c[column_name]
                for columns in _PROVIDERS.values()
                for column_name in columns
            ],
        )
    ).mappings()
    for row in rows:
        configured = _decode_settings(row["catalog_provider_settings"])
        for source, (enabled_column, timeout_column) in _PROVIDERS.items():
            provider_settings = configured.get(source)
            provider_settings = provider_settings if isinstance(provider_settings, dict) else {}
            provider_settings.setdefault("enabled", bool(row[enabled_column]))
            provider_settings.setdefault("timeout", int(row[timeout_column]))
            configured[source] = provider_settings
        bind.execute(
            settings.update()
            .where(settings.c.id == row["id"])
            .values(catalog_provider_settings=json.dumps(configured))
        )

    check_constraints = {
        constraint.get("name")
        for constraint in sa.inspect(bind).get_check_constraints("system_settings")
    }
    with op.batch_alter_table("system_settings") as batch_op:
        if "check_external_catalog_timeouts" in check_constraints:
            batch_op.drop_constraint("check_external_catalog_timeouts", type_="check")
        for columns in reversed(tuple(_PROVIDERS.values())):
            batch_op.drop_column(columns[1])
            batch_op.drop_column(columns[0])


def downgrade() -> None:
    """Restore source-specific settings and remove generic catalog settings."""
    with op.batch_alter_table("system_settings") as batch_op:
        for source, (enabled_column, timeout_column) in _PROVIDERS.items():
            batch_op.add_column(
                sa.Column(enabled_column, sa.Boolean(), nullable=False, server_default=sa.true())
            )
            batch_op.add_column(
                sa.Column(
                    timeout_column,
                    sa.Integer(),
                    nullable=False,
                    server_default=str(_TIMEOUT_DEFAULTS[source]),
                )
            )
        batch_op.create_check_constraint(
            "check_external_catalog_timeouts",
            "bnf_timeout >= 1 AND bnf_timeout <= 60 AND "
            "google_books_timeout >= 1 AND google_books_timeout <= 60 AND "
            "sudoc_timeout >= 1 AND sudoc_timeout <= 60",
        )

    bind = op.get_bind()
    settings = sa.table(
        "system_settings",
        sa.column("id", sa.Integer),
        sa.column("catalog_provider_settings", sa.Text),
        *[
            sa.column(column_name, sa.Boolean if column_name.endswith("enabled") else sa.Integer)
            for columns in _PROVIDERS.values()
            for column_name in columns
        ],
    )
    rows = bind.execute(sa.select(settings.c.id, settings.c.catalog_provider_settings)).mappings()
    for row in rows:
        configured = _decode_settings(row["catalog_provider_settings"])
        values = {}
        for source, (enabled_column, timeout_column) in _PROVIDERS.items():
            provider_settings = configured.get(source)
            if isinstance(provider_settings, dict):
                if "enabled" in provider_settings:
                    values[enabled_column] = bool(provider_settings["enabled"])
                if "timeout" in provider_settings:
                    values[timeout_column] = int(provider_settings["timeout"])
        if values:
            bind.execute(settings.update().where(settings.c.id == row["id"]).values(**values))

    op.drop_column("system_settings", "catalog_endpoints")
    op.drop_column("system_settings", "catalog_provider_settings")
    op.drop_column("system_settings", "catalog_provider_order")
