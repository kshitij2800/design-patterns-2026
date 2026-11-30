# Phases

## Phase 1 — Skeleton 
Three-tier project setup: FastAPI backend, PostgreSQL with Alembic migrations, React + TypeScript frontend.

## Phase 2 — Factory Method
Adds `devices` table, sensor creators, `/api/sensors` endpoint, and fills the Sensors dashboard section.

## Phase 3 — Abstract Factory
Provisions coherent simulation and edge device kits (sensors + actuators) via family factories, adds `device_family` column, `/api/devices` endpoints, and a dashboard Devices section.

## Phase 4 — Builder 
Assembles a validated location configuration (location name plus one or more zones with VWC moisture thresholds and a schedule) via `LocationConfigBuilder`, and saves it transactionally to new `locations` and `zones` tables. Adds nullable `zone_id` and `location_id` columns to `devices`, a separate zone-assignment service, and `/api/locations` endpoints for creating, listing, reading and deleting locations, managing zones, and listing the devices in a zone, plus `PATCH /api/devices/{id}/zone`. Fills the dashboard Configuration section and adds a zone picker to each device card.

## Phase 5 — Adapter 
Reads sensors through a `SensorPort` with three adapters (simulation, vendor stub, MQTT payload translator) and adds an `ActuatorPort` with a simulation adapter. Every reading is stored in a new `sensor_readings` table through one ingest path (`ReadingIngest`). Adds `sampling_interval_seconds` and `tracking_enabled` columns to `devices`, a background simulation sampler, `POST /api/sensors/{id}/read`, `GET /api/sensors/{id}/readings` and `PATCH /api/devices/{id}/sampling`, and sensor cards with "Read now", a source badge and sampling controls.

## Phase 6 — Strategy 
Adds pluggable irrigation strategies behind one `AutomationStrategy.decide(context)` interface, with `ConservativeMoistureStrategy` (irrigates below the zone's low threshold) and `AggressiveMoistureStrategy` (irrigates below the middle of the band). The active `strategy_key` is stored per location in a new `automation_rules` table (unique `location_id`). Adds `PUT /api/locations/{id}/automation` and `POST /api/locations/{id}/automation/evaluate`, which evaluates each zone using its thresholds from `zones` and the latest moisture reading from sensors assigned to that zone, and returns a recommendation (`irrigate` or `wait`) with a reason. Fills the dashboard Automation section with a strategy panel for saving a strategy and evaluating it.

## Phase 7 — Facade 
Adds `LocationOverviewFacade.get_overview(location_id)`, one entry point that combines the location and its zones, the devices assigned to those zones, the newest reading per assigned device (any source) and the saved strategy into one `LocationOverviewDto`. When a strategy key is saved, `last_recommendation` is computed on each request by the existing automation evaluate service; it is never stored. Adds `GET /api/locations/{id}/overview` (the handler's only collaborator is the facade) and fills the dashboard Overview section with count, strategy, recommendation and per-zone cards from that one response. No new table.

## Phase 8 — State 
Adds a persisted actuator lifecycle behind `ActuatorContext`, which guards every transition against a domain transition table (`off`, `idle`, `running`, `error`, `maintenance`) rather than letting routers or React encode `if state == ...` rules. State is stored per actuator in a new `actuator_states` table (seeded to `idle` for existing actuators), not kept only in process memory — confirmed by surviving a backend restart. `GET /api/devices` gains `state` and `allowed_commands` per actuator, and `POST /api/devices/{id}/transition` applies a guarded transition (404 missing actuator, 409 illegal transition — nothing is written on rejection). Adds color-coded state badges to actuator cards on the dashboard, with `allowed_commands` shown as a tooltip. Sets up Phase 10 (Command), which will consult the same `allowed_commands`/state guard before executing a command.


## Phase 9 — Decorator 
Wraps `ActuatorPort` in two decorators — `LoggingActuatorDecorator` (outermost, always writes a row) and `MaxRunTimeActuatorDecorator` (rejects `apply()` when the actuator has been `running` for 30+ minutes per `actuator_states.updated_at`, and never calls the inner component when it blocks) — composed in front of the Phase 5 `SimulationActuatorAdapter`. Every attempt is persisted to a new `actuator_execution_log` table (`success`, `policy_applied`, `message`, `created_at`); a blocked attempt is visible as `success=false` with `policy_applied: ["maxRunTime", "logging"]` and the message `Max run time exceeded`. Adds `GET /api/actuators/executions` and a demo `POST /api/actuators/{id}/apply` route (Phase 10 replaces the demo route with the real command endpoint), plus an Execution Log table on the dashboard.

## Phase 10 — Command 
Wraps every actuator request in a command object (`StartPumpCommand`, `StopPumpCommand`, `SetLightLevelCommand`) behind one `Command.execute(port)` interface, looked up by `command_type` in a registry and run by a `CommandInvoker` that never branches on the type. `CommandService` checks the actuator's `allowed_commands` first (not allowed → `rejected`, 409, no apply, no state write), runs the command through the Phase 9 decorator stack from `build_actuator_port` (a max-run-time block → `failed`, state unchanged), then transitions state only when the command's `target_state` differs, and records every attempt in a new `command_log` table. Adds `POST /api/commands` and `GET /api/commands?limit=` (newest first), and a Controls section with buttons enabled from `allowed_commands` plus a command history table. The demo `POST /api/actuators/{id}/apply` route from Phase 9 is removed.

## Phase 11 — Observer
Adds an in-process `EventBus` (`subscribe(event_type, handler)` / `publish(event)`) and four domain events: `ReadingCreated`, `ThresholdCrossed`, `CommandFailed` and `ActuatorStateChanged`. Publishers only call `bus.publish` and never import the alerts repository. `ReadingIngest.record` publishes `reading.created` after every stored reading, but only while the device's `tracking_enabled` is true, so manual read, the sampler and MQTT translation share one rule. `CommandService` publishes `command.failed` when the max-run-time decorator blocks a command. `CommandService` and `ActuatorStateService` publish `state.changed` after every successful state save. Two subscribers react: `MoistureThresholdSubscriber` publishes `threshold.crossed` for a `vwc` reading strictly below its zone's `moisture_threshold_low` (no zone → no event), and `AlertPersistenceSubscriber` writes one active row to a new `alerts` table: `threshold.crossed` (warning), `command.failed` (warning, e.g. `Max run time exceeded`) or `state.changed` (critical, only for `error`). `location_id` and `zone_id` are copied from the device and stay null for an unassigned device. All three alert FKs are nullable with `ON DELETE SET NULL`. Both subscribers are wired in one place, `build_event_bus(session)`. Adds `GET /api/alerts` (default `status=active`, `limit` 1–200, optional `since`, `location_id`, `zone_id`; any other status → 400), mounted through the health router so `main.py` is unchanged. Adds an Events section on the dashboard that polls the API every 5 seconds with location and zone filters. Alerts come from the database, so they survive a refresh. `services/realtime.ts` is a no-op stub that Phase 12 replaces with the dashboard WebSocket.

## Phase 12 — Production API, WebSocket, schema hardening (current)
Not a pattern lab: hardens what Phases 2–11 built. Every REST route the dashboard uses is under `/api` (only `/health` stays unprefixed; the alerts router is now registered in `main.py`), and `api.ts` is the one place that holds the API base URL. A forward-only `schema_hardening` revision adds `ON DELETE` rules to the four device FKs that had none (readings and actuator state `CASCADE`, execution and command logs `RESTRICT`), indexes `alerts (status, created_at DESC)` and `alerts (location_id, created_at DESC)`, and idempotently seeds a demo location, zone, pump and a simulation moisture sensor on a 5-second interval with tracking on. A dashboard WebSocket at `WS /api/ws` forwards `reading.created`, `alert.created` (new event, published by `AlertPersistenceSubscriber` after each insert) and `actuator.state_changed` from the same EventBus. `build_event_bus` attaches the one dashboard subscriber, and the connection manager hands each message to the event loop. `realtime.ts` opens the socket and reconnects with backoff. Sensor cards update in place and stop the readings poll while connected, the Events feed reloads on `alert.created` instead of polling, the Overview zone cards update from `zone_id`, and the header shows connected / connecting / down. Device HTTP (`GET /api/devices/{id}/sampling`, `POST /api/devices/{id}/readings`) and an optional MQTT subscriber (Compose profile, started only when `MQTT_BROKER_URL` is set) both go through the Phase 5 translator (`source` `http` / `mqtt`) and then `ReadingIngest`. Sampling PATCH for an `mqtt` device also publishes retained config when a broker is set.

## Migration chain

| Revision | Name | Phase |
|---|---|---|
| `001` | baseline | 1 |
| `d85a3dfe1eac` | devices | 2 |
| `f8e3509e2d13` | device_family | 3 |
| `28075874ce60` | locations_and_zones | 4 |
| `5934a177ae0a` | sensor_readings | 5 |
| `63054af956c6` | automation_rules | 6 |
| `6372b425324c` | actuator_states | 8 |
| `89dcb4b67552` | actuator_execution_log | 9 |
| `578714a13e5e` | command_log | 10 |
| `7f8c1858f813` | alerts | 11 |
| `65df3a0bbecd` | schema_hardening | 12 |
