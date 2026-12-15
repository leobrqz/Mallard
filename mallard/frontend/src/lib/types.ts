export interface Permissions {
  commands: boolean;
  terminal: boolean;
  logs: boolean;
  schedule: boolean;
  backup: boolean;
  files: boolean;
  config: boolean;
  players: boolean;
}

export interface ServerRow {
  id: string;
  name: string;
  type: string;
  running: boolean;
  online: number;
  max: number;
  version: string | null;
  description: string | null;
  sampled_at: string | null;
  stale: boolean;
  permissions?: Permissions;
}

export interface PlayerRef {
  name: string;
  id: string | null;
}

export interface Stats {
  running: boolean;
  crashed: boolean;
  online: number;
  max: number;
  players: PlayerRef[];
  version: string | null;
  description: string | null;
  cpu: number | null;
  mem_bytes: number | null;
  mem_percent: number | null;
  world_name: string | null;
  started: string | null;
  sampled_at: string | null;
  stale: boolean;
  available: boolean;
}

export interface HostStats {
  cpu_usage: number | null;
  cpu_cores: number | null;
  mem_percent: number | null;
  mem_usage: string | null;
  mem_total: string | null;
  sampled_at: string | null;
}

export interface BackupSummary {
  latest_success: { name: string; policy_name?: string; status: string; message: string; at: string | null; size?: string } | null;
  configured: { name: string; status: string; message: string; file_count?: number }[];
}

export interface HistoryPoint {
  t: string | null;
  online: number;
  cpu: number;
  mem_mb: number;
  mem_percent: number;
  running: boolean;
}

export interface OverviewData {
  server: ServerRow;
  permissions: Permissions;
  stats: Stats;
  host: HostStats | null;
  backup: BackupSummary;
  history: { range: string; points: HistoryPoint[] };
  recent_logs: string[];
  logs_allowed: boolean;
}

export interface BridgeStatus {
  available: boolean;
  mode: string;
  reason: string;
  provider: string;
}

export interface ArgSpec {
  name: string;
  kind: string;
  values?: string[];
  required?: boolean;
  optional?: boolean;
  when?: string;
  hint?: string;
}

export interface CommandDef {
  name: string;
  syntax: string;
  summary: string;
  source: string;
  args: ArgSpec[];
  aliases?: string[];
  alias_of?: string;
}

export interface Catalog {
  version: string | null;
  assumed_version: boolean;
  edition: string;
  commands: CommandDef[];
  bridge_commands?: number;
}

export interface BridgeSuggestion {
  value: string;
  detail: string;
  source: string;
}

export interface BackupFile {
  name: string;
  path: string;
  size_bytes: number;
  size: string;
  modified_at: string | null;
}

export interface BackupPolicy {
  id: string;
  name: string;
  type: string;
  enabled: boolean;
  default: boolean;
  compress: boolean;
  shutdown: boolean;
  max_backups: number;
  status: string;
  message: string;
  files: BackupFile[];
}

export interface BackupsData {
  server: ServerRow;
  permissions: Permissions;
  running: boolean;
  policies: BackupPolicy[];
}

export interface BannedPlayer {
  name: string;
  uuid: string | null;
  reason: string;
  source: string;
  created: string | null;
  expires: string | null;
}

export interface PlayersData {
  server: ServerRow;
  permissions: Permissions;
  stats: Stats;
  online: PlayerRef[];
  banned: BannedPlayer[];
  ops: string[];
}

export interface LogsPayload {
  lines: string[];
  source: string | null;
  truncated: boolean;
  permission: boolean;
}

export interface ConsoleContext {
  server: ServerRow;
  permissions: Permissions;
  stats: Stats;
  logs: LogsPayload;
  catalog: Catalog;
  players: PlayerRef[];
  bridge: BridgeStatus;
  limits: { history_lines: number; command_length: number };
}

export interface MeData {
  user: { id: string; username: string; superuser: boolean; roles: string[] };
  servers: ServerRow[];
  product: { name: string; version: string; upstream: string };
  bridge: BridgeStatus;
}

export interface LogLine {
  id: number;
  text: string;
  level: 'info' | 'warn' | 'error' | 'debug' | 'unknown';
}
