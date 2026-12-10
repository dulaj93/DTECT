export type Role = "operator" | "supervisor" | "engineer" | "quality" | "maintenance" | "admin" | "superadmin";
export interface User { id: string; role: Role; station: boolean; password_change_required: boolean }
export const SESSION_IDLE_MS = 15 * 60 * 1000;
export const PASSWORD_MIN = 4;
export const PASSWORD_MAX = 128;

// Mirrors the backend models (backend/dtect/domain/recipe.py, engine/runner.py).

export interface Tap {
  label: string;
  voltage: number;
  relay_b: number | null;
  pin?: number | string | null;
  wire_color: string;
}

export interface Winding {
  id: string;
  voltage: number;
  relay_a: number | null;
  relay_b: number | null;
  start_pin?: number | string | null;
  end_pin?: number | string | null;
  wire_color_start: string;
  wire_color_end: string;
  dot_polarity: boolean;
  winding_type: string;
  taps: Tap[];
}

export interface Segment {
  node_a: string;
  node_b: string;
  nominal_voltage: number;
}

export interface Rule {
  id: string;
  excitation_segment: Segment;
  measurement_segment: Segment;
  tolerance_percent: number;
  minimum_absolute_delta: number;
  measurement_type: string;
  critical: boolean;
  enabled: boolean;
  _label: string;
}

export interface Recipe {
  name: string;
  transformer_id: string;
  type: string;
  rated_power_va: number;
  rated_frequency_hz: number;
  notes: string;
  primary: Winding[];
  secondary: Winding[];
  auto_matrix: { enabled: boolean; energize_winding: string | null; energize_tap_index: number | null };
  ratio_rules: Rule[];
  test: { supply_level: number; tolerance_percent: number; minimum_absolute_delta: number; phase_check: boolean };
}

export interface RecipeSummary {
  disabled?: boolean;
  revision: number;
  status: "draft" | "review" | "approved" | "superseded";
  author: string;
  reviewer: string | null;
  comment: string;
  transformer_id: string;
  name: string;
  type?: string;
  rated_power_va?: number;
  supply_level?: number;
  windings?: number;
  steps?: number;
  problems?: number;
  modified?: number;
  error: string | null;
}

export interface RouteInfo {
  kind: "A" | "B";
  a1: number | null;
  a2: number | null;
  b: number | null;
  relays: number[];
}

export interface Step {
  index: number;
  rule_id: string;
  label: string;
  winding_id: string;
  tap_index: number | null;
  energizing_tap: boolean;
  nominal_voltage: number;
  excitation_nominal: number;
  tolerance_percent: number;
  minimum_absolute_delta: number;
  critical: boolean;
  phase_check: boolean;
  route: RouteInfo | null;
  route_error: string | null;
}

export type StepStatus = "pending" | "measuring" | "pass" | "fail" | "skipped";

export interface RunStep extends Step {
  status: StepStatus;
  measured?: number;
  applied?: number;
  expected?: number;
  deviation?: number;
  deviation_percent?: number | null;
  window?: number;
  phase?: boolean | null | string;
  phase_percent?: number | null;   // average share of HIGH on the phase input
  spread?: number | null;          // max − min of the V2 readings used
  error?: string | null;           // e.g. "V2 reading not stable"
  checks?: string;                 // "2✓ 0✗": passing / failing checks
  attempts?: { measured: number | null; applied: number | null; passed: boolean; error: string | null }[];
  passed?: boolean;
}

export type RunState = "idle" | "confirm" | "running" | "done";
export type Verdict = "PASS" | "FAIL" | "ABORTED" | "ERROR";

export interface RunSnapshot {
  state: RunState;
  recipe: null | {
    transformer_id: string;
    revision: number;
    name: string;
    supply_level: number;
    energize_winding: string | null;
    excitation_nominal: number;
  };
  supply_mode: "manual" | "auto";
  operator: string;
  serial: string;
  order_ref: string | null;
  order_id: string | null;
  scan_permit: string | null;
  simulated: boolean;
  steps: RunStep[];
  current: number;
  verdict: Verdict | null;
  message: string;
  notes: string[];
  started_at: string | null;
  finished_at: string | null;
  applied_voltage: number | null;
  result_id: string | null;
  session: { tested: number; passed: number; failed: number };
}

export interface MeterStatus {
  channel: string;
  serial: string;
  simulated: boolean;
  connected: boolean;
  value: number | null;
  mode: string | null;
  overload: boolean;
  display: string;
  voltage_mode: boolean | null;
  error: string | null;
}

export interface BenchStatus {
  simulated: boolean;
  shutdown_failed: boolean;
  board: { connected: boolean; port: string | null; ident: string | null; error: string | null; watchdog_tripped: boolean };
  route: RouteInfo | null;
  supply: { mode: "manual" | "auto"; level: number | null };
  v1: MeterStatus | null;
  v2: MeterStatus | null;
}

export interface Issue {
  level: "error" | "warning";
  message: string;
  where: string;
}

export interface Meta {
  wire_colors: Record<string, string>;
  supply_levels: number[];
  relay_groups: Record<string, number[]>;
  kiosk_exit?: boolean;   // Raspberry Pi maintenance command is installed
  terminal_exit?: boolean;
}

export interface Settings {
  station_name: string;
  hardware: { simulate: boolean; relay_port: string; relay_baud: number; heartbeat_s: number };
  meters: { v1_serial: string; v2_serial: string };
  supply: { mode: "manual" | "auto"; levels: number[]; v1_tolerance_percent: number };
  run: {
    settle_s: number; samples: number; phase_check: boolean; supply_settle_s: number;
    stable_tolerance_percent: number; stable_min_delta_v: number; stable_timeout_s: number;
    phase_samples: number; phase_threshold_percent: number;
    pass_confirmations: number; fail_confirmations: number;
  };
}

export interface ResultSummary {
  order_ref?: string | null;
  revision?: number;
  time: string;
  transformer_id: string;
  transformer: string;
  serial: string;
  operator: string;
  verdict: Verdict;
  passed_steps: number;
  total_steps: number;
  applied_voltage: number | null;
  result_id: string;
  started_at: string;
}
