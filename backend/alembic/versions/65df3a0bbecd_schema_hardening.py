"""schema_hardening

Phase 12. Forward-only hardening on top of Phases 2-11 (no earlier revision is edited):
- ON DELETE for the device FKs that had none:
    sensor_readings, actuator_states   -> CASCADE  (rows belong to the device)
    actuator_execution_log, command_log -> RESTRICT (audit history blocks deleting the device)
- indexes: alerts (status, created_at DESC), alerts (location_id, created_at DESC)
  (sensor_readings (device_id, recorded_at DESC) and command_log (created_at DESC) already exist)
- idempotent demo seed: fixed ids + ON CONFLICT DO NOTHING

Revision ID: 65df3a0bbecd
Revises: 7f8c1858f813
Create Date: 2026-11-30 23:33:53.865239

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '65df3a0bbecd'
down_revision: Union[str, Sequence[str], None] = '7f8c1858f813'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# The four device FKs that were created without a name; Postgres named them <table>_device_id_fkey.
FK_POLICY = {
    "sensor_readings": "CASCADE",
    "actuator_states": "CASCADE",
    "actuator_execution_log": "RESTRICT",
    "command_log": "RESTRICT",
}

# Fixed ids so the seed can run on any database, any number of times.
DEMO_LOCATION = "00000000-0000-4000-8000-000000000001"
DEMO_ZONE = "00000000-0000-4000-8000-000000000002"
DEMO_SENSOR = "00000000-0000-4000-8000-000000000003"
DEMO_PUMP = "00000000-0000-4000-8000-000000000004"
DEMO_READING = "00000000-0000-4000-8000-000000000005"


def _set_fk(table: str, ondelete: str | None) -> None:
    name = f"{table}_device_id_fkey"
    op.drop_constraint(name, table, type_="foreignkey")
    op.create_foreign_key(name, table, "devices", ["device_id"], ["id"], ondelete=ondelete)


def upgrade() -> None:
    for table, policy in FK_POLICY.items():
        _set_fk(table, policy)

    op.create_index(
        "ix_alerts_status_created_at", "alerts",
        ["status", sa.literal_column("created_at DESC")], unique=False,
    )
    op.create_index(
        "ix_alerts_location_id_created_at", "alerts",
        ["location_id", sa.literal_column("created_at DESC")], unique=False,
    )

    # ---- idempotent seed: one location, one zone, a 5 s simulation sensor, a pump, one reading ----
    op.execute(f"""
        INSERT INTO locations (id, name) VALUES ('{DEMO_LOCATION}', 'Demo Greenhouse')
        ON CONFLICT (id) DO NOTHING
    """)
    op.execute(f"""
        INSERT INTO zones (id, location_id, name, moisture_threshold_low, moisture_threshold_high)
        VALUES ('{DEMO_ZONE}', '{DEMO_LOCATION}', 'Demo Bench', 0.20, 0.40)
        ON CONFLICT (id) DO NOTHING
    """)
    op.execute(f"""
        INSERT INTO devices (id, device_type, role, device_family, display_name, default_config,
                             location_id, zone_id, sampling_interval_seconds, tracking_enabled)
        VALUES
          ('{DEMO_SENSOR}', 'moisture_sensor', 'sensor', 'simulation', 'Demo Moisture (live)',
           '{{"unit": "vwc", "protocol": "simulation"}}', '{DEMO_LOCATION}', '{DEMO_ZONE}', 5, true),
          ('{DEMO_PUMP}', 'water_pump', 'actuator', 'simulation', 'Demo Pump',
           '{{"protocol": "simulation", "flow_rate_lph": 12}}', '{DEMO_LOCATION}', '{DEMO_ZONE}', 300, true)
        ON CONFLICT (id) DO NOTHING
    """)
    op.execute(f"""
        INSERT INTO actuator_states (device_id, state) VALUES ('{DEMO_PUMP}', 'idle')
        ON CONFLICT (device_id) DO NOTHING
    """)
    op.execute(f"""
        INSERT INTO sensor_readings (id, device_id, value, unit, source, recorded_at)
        VALUES ('{DEMO_READING}', '{DEMO_SENSOR}', 0.3100, 'vwc', 'simulation', now())
        ON CONFLICT (id) DO NOTHING
    """)


def downgrade() -> None:
    # Seed rows: readings/state cascade with the devices; the zone cascades with the location.
    # The demo pump's audit rows are RESTRICT, so they are removed first.
    for table in ("command_log", "actuator_execution_log"):
        op.execute(f"DELETE FROM {table} WHERE device_id IN ('{DEMO_SENSOR}', '{DEMO_PUMP}')")
    op.execute(f"DELETE FROM devices WHERE id IN ('{DEMO_SENSOR}', '{DEMO_PUMP}')")
    op.execute(f"DELETE FROM locations WHERE id = '{DEMO_LOCATION}'")

    op.drop_index("ix_alerts_location_id_created_at", table_name="alerts")
    op.drop_index("ix_alerts_status_created_at", table_name="alerts")
    for table in FK_POLICY:
        _set_fk(table, None)            # back to Postgres' default NO ACTION
