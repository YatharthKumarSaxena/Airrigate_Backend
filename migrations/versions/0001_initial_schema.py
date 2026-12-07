"""Initial Airrigate telemetry schema with constraints and indexes.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-07 13:10:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create farms, zones, devices, readings, and rejections tables."""
    op.create_table(
        "farms",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("gateway_key_hash", sa.String(length=128), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_farms")),
        sa.UniqueConstraint("name", name=op.f("uq_farms_name")),
    )
    op.create_index(
        "ix_farms_gateway_key_hash",
        "farms",
        ["gateway_key_hash"],
        unique=True,
    )

    op.create_table(
        "zones",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("farm_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("area_hectares", sa.Float(), nullable=False),
        sa.CheckConstraint("area_hectares > 0", name=op.f("ck_zones_area_positive")),
        sa.ForeignKeyConstraint(
            ["farm_id"],
            ["farms.id"],
            name=op.f("fk_zones_farm_id_farms"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_zones")),
        sa.UniqueConstraint("farm_id", "name", name="uq_zones_farm_name"),
    )
    op.create_index("ix_zones_farm_id", "zones", ["farm_id"], unique=False)

    op.create_table(
        "devices",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("zone_id", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.CheckConstraint(
            "type IN ('flow_meter', 'soil_moisture')",
            name=op.f("ck_devices_device_type_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["zone_id"],
            ["zones.id"],
            name=op.f("fk_devices_zone_id_zones"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_devices")),
    )
    op.create_index("ix_devices_zone_id", "devices", ["zone_id"], unique=False)

    op.create_table(
        "readings",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("device_id", sa.String(length=64), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("seq >= 0", name=op.f("ck_readings_seq_non_negative")),
        sa.ForeignKeyConstraint(
            ["device_id"],
            ["devices.id"],
            name=op.f("fk_readings_device_id_devices"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_readings")),
        sa.UniqueConstraint("device_id", "seq", name="uq_readings_device_seq"),
    )
    op.create_index(
        "ix_readings_device_ts_id",
        "readings",
        ["device_id", "ts", "id"],
        unique=False,
    )

    op.create_table(
        "rejections",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("farm_id", sa.Integer(), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("raw_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reason", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(
            ["farm_id"],
            ["farms.id"],
            name=op.f("fk_rejections_farm_id_farms"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rejections")),
    )
    op.create_index(
        "ix_rejections_farm_reason_received",
        "rejections",
        ["farm_id", "reason", "received_at", "id"],
        unique=False,
    )


def downgrade() -> None:
    """Drop all telemetry tables in reverse dependency order."""
    op.drop_index("ix_rejections_farm_reason_received", table_name="rejections")
    op.drop_table("rejections")
    op.drop_index("ix_readings_device_ts_id", table_name="readings")
    op.drop_table("readings")
    op.drop_index("ix_devices_zone_id", table_name="devices")
    op.drop_table("devices")
    op.drop_index("ix_zones_farm_id", table_name="zones")
    op.drop_table("zones")
    op.drop_index("ix_farms_gateway_key_hash", table_name="farms")
    op.drop_table("farms")
