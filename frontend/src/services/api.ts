export const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";

async function readError(res: Response, fallback: string): Promise<Error> {
  try {
    const body = await res.json();
    if (typeof body.detail === "string") return new Error(body.detail);
    if (Array.isArray(body.detail)) {
      return new Error(
        body.detail.map((d: { msg?: string }) => d.msg ?? "Invalid input").join("; ")
      );
    }
  } catch {
  }
  return new Error(fallback);
}

export interface HealthResponse {
  status: string;
  db: "ok" | "fail";
}

export async function fetchHealth(): Promise<HealthResponse> {
  const res = await fetch(`${API_BASE}/health`);
  if (!res.ok) throw new Error("Health check failed");
  return res.json();
}

export interface SensorDto {
  id: string;
  device_type: string;
  display_name: string;
  default_config: Record<string, unknown>;
  sampling_interval_seconds: number;
  tracking_enabled: boolean;
}

export async function fetchSensors(): Promise<SensorDto[]> {
  const res = await fetch(`${API_BASE}/api/sensors`);
  if (!res.ok) throw new Error("Failed to fetch sensors");
  return res.json();
}

export async function createSensor(
  type: string,
  displayName?: string
): Promise<SensorDto> {
  const res = await fetch(`${API_BASE}/api/sensors`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ type, display_name: displayName ?? null }),
  });
  if (!res.ok) throw new Error("Failed to create sensor");
  return res.json();
}

export type DeviceFamily = "simulation" | "edge";

export interface DeviceDto {
  id: string;
  device_type: string;
  role: "sensor" | "actuator";
  device_family: string;
  display_name: string;
  default_config: Record<string, unknown>;
  state: string | null;
  allowed_commands: string[];
  zone_id: string | null;
  location_id: string | null;
}

export async function fetchDevices(params?: {
  family?: DeviceFamily;
  role?: string;
}): Promise<DeviceDto[]> {
  const query = new URLSearchParams();
  if (params?.family) query.set("family", params.family);
  if (params?.role) query.set("role", params.role);
  const res = await fetch(`${API_BASE}/api/devices?${query}`);
  if (!res.ok) throw new Error("Failed to fetch devices");
  return res.json();
}

export async function provisionDeviceFamily(
  family: DeviceFamily
): Promise<DeviceDto[]> {
  const res = await fetch(`${API_BASE}/api/devices/provision?family=${family}`, {
    method: "POST",
  });
  if (!res.ok) throw new Error("Provision failed");
  return res.json();
}


export interface ZoneInput {
  name: string;
  moisture_threshold_low: number;
  moisture_threshold_high: number;
  schedule?: Record<string, unknown>;
}

export interface ZoneDto {
  id: string;
  location_id: string;
  name: string;
  moisture_threshold_low: number;
  moisture_threshold_high: number;
  schedule: Record<string, unknown>;
}

export interface LocationSummaryDto {
  id: string;
  name: string;
}

export interface LocationConfigDto {
  location: LocationSummaryDto;
  zones: ZoneDto[];
}

const JSON_HEADERS = { "Content-Type": "application/json" };

export async function fetchLocations(): Promise<LocationSummaryDto[]> {
  const res = await fetch(`${API_BASE}/api/locations`);
  if (!res.ok) throw await readError(res, "Could not load locations.");
  return res.json();
}

export async function createLocationConfig(
  locationName: string,
  zones: ZoneInput[]
): Promise<LocationConfigDto> {
  const res = await fetch(`${API_BASE}/api/locations/config`, {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify({ location_name: locationName, zones }),
  });
  if (!res.ok) throw await readError(res, "Could not create location.");
  return res.json();
}

export async function fetchLocationConfig(locationId: string): Promise<LocationConfigDto> {
  const res = await fetch(`${API_BASE}/api/locations/${locationId}/config`);
  if (!res.ok) throw await readError(res, "Could not load location.");
  return res.json();
}

export async function deleteLocation(locationId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/locations/${locationId}`, { method: "DELETE" });
  if (!res.ok) throw await readError(res, "Could not delete location.");
}

export async function addZone(locationId: string, zone: ZoneInput): Promise<ZoneDto> {
  const res = await fetch(`${API_BASE}/api/locations/${locationId}/zones`, {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify(zone),
  });
  if (!res.ok) throw await readError(res, "Could not add zone.");
  return res.json();
}

export async function updateZone(
  locationId: string,
  zoneId: string,
  zone: ZoneInput
): Promise<ZoneDto> {
  const res = await fetch(`${API_BASE}/api/locations/${locationId}/zones/${zoneId}`, {
    method: "PATCH",
    headers: JSON_HEADERS,
    body: JSON.stringify(zone),
  });
  if (!res.ok) throw await readError(res, "Could not update zone.");
  return res.json();
}

export async function deleteZone(locationId: string, zoneId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/locations/${locationId}/zones/${zoneId}`, {
    method: "DELETE",
  });
  if (!res.ok) throw await readError(res, "Could not delete zone.");
}

export async function fetchZoneDevices(locationId: string, zoneId: string): Promise<DeviceDto[]> {
  const res = await fetch(`${API_BASE}/api/locations/${locationId}/zones/${zoneId}/devices`);
  if (!res.ok) throw await readError(res, "Could not load zone devices.");
  return res.json();
}

export async function assignDeviceZone(deviceId: string, zoneId: string | null): Promise<void> {
  const res = await fetch(`${API_BASE}/api/devices/${deviceId}/zone`, {
    method: "PATCH",
    headers: JSON_HEADERS,
    body: JSON.stringify({ zone_id: zoneId }),
  });
  if (!res.ok) throw await readError(res, "Could not assign zone.");
}

// ---- Phase 5: readings & sampling ----

export interface ReadingDto {
  device_id: string;
  value: number;
  unit: string;
  source: string; // "simulation" | "mqtt" | "http" | "vendor"
  recorded_at: string;
}

export interface SamplingDto {
  device_id: string;
  sampling_interval_seconds: number;
  tracking_enabled: boolean;
}

export async function readSensorNow(sensorId: string): Promise<ReadingDto> {
  const res = await fetch(`${API_BASE}/api/sensors/${sensorId}/read`, { method: "POST" });
  if (!res.ok) throw await readError(res, "Could not read sensor.");
  return res.json();
}

export async function fetchLatestReading(sensorId: string): Promise<ReadingDto | null> {
  const res = await fetch(`${API_BASE}/api/sensors/${sensorId}/readings?limit=1`);
  if (!res.ok) throw await readError(res, "Could not load readings.");
  const rows: ReadingDto[] = await res.json();
  return rows[0] ?? null;
}

export async function updateSampling(
  deviceId: string,
  samplingIntervalSeconds: number,
  trackingEnabled: boolean
): Promise<SamplingDto> {
  const res = await fetch(`${API_BASE}/api/devices/${deviceId}/sampling`, {
    method: "PATCH",
    headers: JSON_HEADERS,
    body: JSON.stringify({
      sampling_interval_seconds: samplingIntervalSeconds,
      tracking_enabled: trackingEnabled,
    }),
  });
  if (!res.ok) throw await readError(res, "Could not update sampling.");
  return res.json();
}

export const STRATEGY_KEYS = ["conservative", "aggressive"] as const;

export interface ZoneRecommendationDto {
  zone_id: string;
  zone_name: string;
  action: string;
  reason: string;
  score: number | null;
}

export interface RecommendationDto {
  location_id: string;
  strategy_key: string;
  action: string;
  reason: string;
  zones: ZoneRecommendationDto[];
}

export async function saveStrategy(locationId: string, strategyKey: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/locations/${locationId}/automation`, {
    method: "PUT",
    headers: JSON_HEADERS,
    body: JSON.stringify({ strategy_key: strategyKey }),
  });
  if (!res.ok) throw await readError(res, "Could not save strategy.");
}

export async function evaluateAutomation(locationId: string): Promise<RecommendationDto> {
  const res = await fetch(`${API_BASE}/api/locations/${locationId}/automation/evaluate`, {
    method: "POST",
  });
  if (!res.ok) throw await readError(res, "Could not evaluate.");
  return res.json();
}

export interface OverviewDeviceDto {
  id: string;
  device_type: string;
  role: string; // "sensor" | "actuator"
  display_name: string;
}

export interface OverviewReadingDto {
  device_id: string;
  value: number;
  unit: string;
  recorded_at: string;
  tracking_enabled: boolean;
  sampling_interval_seconds: number;
}

export interface OverviewZoneDto {
  id: string;
  name: string;
  moisture_threshold_low: number;
  moisture_threshold_high: number;
  devices: OverviewDeviceDto[];
  latest_readings: OverviewReadingDto[];
}

export interface LocationOverviewDto {
  location: LocationSummaryDto;
  device_counts: { sensor: number; actuator: number };
  zones: OverviewZoneDto[];
  strategy_key: string | null;
  last_recommendation: { action: string; reason: string } | null;
}

export async function fetchOverview(locationId: string): Promise<LocationOverviewDto> {
  const res = await fetch(`${API_BASE}/api/locations/${locationId}/overview`);
  if (!res.ok) throw await readError(res, "Could not load overview.");
  return res.json();
}

export interface ExecutionDto {
  id: string;
  device_id: string;
  success: boolean;
  policy_applied: string[];
  message: string | null;
  created_at: string;
}

export async function fetchExecutions(limit = 20): Promise<ExecutionDto[]> {
  const res = await fetch(`${API_BASE}/api/actuators/executions?limit=${limit}`);
  if (!res.ok) throw await readError(res, "Could not load execution log.");
  return res.json();
}

// ---- Phase 10: commands ----

export const COMMAND_TYPES = ["start_pump", "stop_pump", "set_light_level"] as const;
export type CommandType = (typeof COMMAND_TYPES)[number];

export interface CommandLogDto {
  id: string;
  command_type: string;
  device_id: string;
  payload: Record<string, unknown>;
  status: "success" | "failed" | "rejected";
  error_message: string | null;
  created_at: string;
}

// 200 (success/failed) and 409 (rejected) both return a log row, so both resolve.
export async function sendCommand(
  commandType: CommandType,
  deviceId: string,
  payload: Record<string, unknown> = {}
): Promise<CommandLogDto> {
  const res = await fetch(`${API_BASE}/api/commands`, {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify({ command_type: commandType, device_id: deviceId, payload }),
  });
  if (res.ok || res.status === 409) return res.json();
  throw await readError(res, "Could not send command.");
}

export async function fetchCommands(limit = 50): Promise<CommandLogDto[]> {
  const res = await fetch(`${API_BASE}/api/commands?limit=${limit}`);
  if (!res.ok) throw await readError(res, "Could not load command history.");
  return res.json();
}

// ---- Phase 11: alerts (event feed) ----

export interface AlertDto {
  id: string;
  location_id: string | null;
  zone_id: string | null;
  device_id: string | null;
  severity: "info" | "warning" | "critical";
  message: string;
  event_type: string; // "threshold.crossed" | "command.failed" | "state.changed"
  status: "active" | "resolved";
  created_at: string;
}

export interface AlertFilters {
  status?: "active" | "resolved" | "all";
  locationId?: string;
  zoneId?: string;
  since?: string;
  limit?: number;
}

export async function fetchAlerts(filters: AlertFilters = {}): Promise<AlertDto[]> {
  const params = new URLSearchParams();
  if (filters.status) params.set("status", filters.status);
  if (filters.locationId) params.set("location_id", filters.locationId);
  if (filters.zoneId) params.set("zone_id", filters.zoneId);
  if (filters.since) params.set("since", filters.since);
  if (filters.limit) params.set("limit", String(filters.limit));
  const query = params.toString();
  const res = await fetch(`${API_BASE}/api/alerts${query ? `?${query}` : ""}`);
  if (!res.ok) throw await readError(res, "Could not load alerts.");
  return res.json();
}