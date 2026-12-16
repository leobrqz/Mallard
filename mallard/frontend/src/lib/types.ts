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
  crashed?: boolean;
  available?: boolean;
  source?: string | null;
  world_name?: string | null;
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
  source?: string | null;
  live_pending?: boolean;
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
  tps?: number | null;
  tps_5m?: number | null;
  tps_15m?: number | null;
  mspt?: number | null;
  entities?: number | null;
  chunks?: number | null;
  jvm_used_mb?: number | null;
  jvm_max_mb?: number | null;
  gc_runs?: number | null;
  gc_time_ms?: number | null;
  ts?: number;
  max?: number;
  samples?: number;
}

export interface ActiveAlert {
  key: string;
  rule_id: string;
  label: string;
  server_id: string | null;
  since: string | null;
  last_notified: string | null;
  value: number | null;
  message: string;
  severity: string;
}

export interface AlertEvent {
  id: number;
  time: string | null;
  server_id: string | null;
  rule_id: string;
  kind: string;
  severity: string;
  message: string;
  value: number | null;
  discord_status: string;
  ts?: number;
}

export interface AlertRuleConfig {
  label: string;
  description: string;
  enabled: boolean;
  threshold: number | null;
  unit: string;
  duration_seconds: number;
  cooldown_seconds: number;
  recovery_message: string;
}

export interface AlertRulesMap {
  [key: string]: AlertRuleConfig;
}

export interface MonitoringStats {
  host_samples: number;
  server_samples: number;
  event_count: number;
  oldest_sample: string | null;
  newest_sample: string | null;
  db_bytes: number;
  collector_alive: boolean;
  last_collection: Record<string, unknown> | null;
}

export interface AlertSettingsData {
  config: {
    retention_days: number;
    sample_interval_seconds: number;
    discord_enabled: boolean;
    discord_webhook_url_masked: string;
    has_discord_webhook: boolean;
    rules: AlertRulesMap;
  };
  stats: MonitoringStats;
  active: ActiveAlert[];
  recent_events: AlertEvent[];
  ranges: string[];
  notes: string[];
}

export interface HistoryData {
  range: string;
  from: string | null;
  to: string | null;
  bucket_seconds: number;
  samples: number;
  points: (HistoryPoint & { ts: number; max?: number; samples?: number })[];
  oldest_sample?: string | null;
  newest_sample?: string | null;
  retention_days?: number;
  sample_interval_seconds?: number;
  source: string;
  events?: AlertEvent[];
  last_collected?: string | null;
  stale?: boolean;
  series_sources?: Record<string, string | null>;
  from_ts?: number;
  to_ts?: number;
}

export interface HostHistoryData {
  range: string;
  from: string | null;
  to: string | null;
  bucket_seconds: number;
  samples: number;
  points: {
    t: string | null;
    ts: number;
    cpu: number | null;
    mem_percent: number | null;
    disk_free_percent: number | null;
    disk_free_bytes: number | null;
    disk_read_bps: number | null;
    disk_write_bps: number | null;
    net_sent_bps: number | null;
    net_recv_bps: number | null;
    samples: number;
  }[];
  oldest_sample?: string | null;
  newest_sample?: string | null;
  last_collected?: string | null;
  stale?: boolean;
  retention_days?: number;
  sample_interval_seconds?: number;
  source: string;
}

export interface CorrelationData {
  ts: number;
  window_seconds: number;
  from: string | null;
  to: string | null;
  from_ts: number;
  to_ts: number;
  sample: HistoryPoint | null;
  before: HistoryPoint | null;
  after: HistoryPoint | null;
  alerts: { active: ActiveAlert[]; events: AlertEvent[] };
  events: AlertEvent[];
  console_lines?: { time: string | null; ts: number | null; level: string; text: string }[];
  logs_allowed?: boolean;
  source: string;
}

export interface WorldsActionResponse {
  action: string;
  name: string;
  new_name?: string;
  backup?: { filename: string; size_bytes: number; created_at: string };
}

export interface ServerOverviewCard extends ServerRow {
  crashed?: boolean;
  available?: boolean;
  source?: string | null;
  world_name?: string | null;
  players?: PlayerRef[];
  active_alerts?: ActiveAlert[];
  latest_backup?: BackupSummary['latest_success'];
  telemetry?: TelemetryInfo;
}

export interface ServersOverviewData {
  servers: ServerOverviewCard[];
  can_create_server: boolean;
}

export interface ServerOptionsData {
  can_create: boolean;
  platforms: {
    id: string;
    label: string;
    monitoring_type: string;
    default_port: number;
    modes: string[];
    requires_eula?: boolean;
  }[];
  minecraft_java: {
    categories: {
      id: string;
      label: string;
      types: { id: string; versions: string[]; count?: number }[];
    }[];
    cache_available?: boolean;
    cache_last_refreshed?: string | null;
  };
  roles: { id: number; name: string }[];
  imports: { name: string; size_bytes: number; modified_at: string | null }[];
  defaults: {
    host: string;
    mem_min: number;
    mem_max: number;
    ports: Record<string, number>;
  };
  max_upload_bytes?: number;
}

export interface PanelConfigData {
  config: Record<string, any>;
}

export interface PlanPlayer {
  name: string;
  playtime_seconds: number;
  sessions: number | null;
  last_seen: string | null;
  registered_at: string | null;
  activity_index: string;
  geolocation: string;
}

export interface PlanSession {
  player: string;
  start: string | null;
  end: string | null;
  duration_seconds: number;
  world: string;
  server_name: string;
  deaths: number;
  mob_kills: number;
  online: boolean;
}

export interface PlanData {
  server: ServerRow;
  permissions: Permissions;
  detected: boolean;
  available: boolean;
  reason: string;
  players: PlanPlayer[];
  sessions: PlanSession[];
  server_uuid: string | null;
  source_url: string | null;
}

export interface TelemetryGc {
  name: string;
  count: number;
  time_ms: number;
}

export interface TelemetryWorld {
  name: string;
  players: number;
  entities: number;
  loaded_chunks: number;
}

export interface TelemetryPlayer {
  name: string;
  ping_ms: number;
  world: string;
}

export interface TelemetryInfo {
  available: boolean;
  reason?: string;
  source?: string;
  captured_at_ms?: number | null;
  tps?: number[];
  mspt?: number | null;
  jvm?: {
    used_bytes: number;
    total_bytes: number;
    max_bytes: number;
    uptime_ms: number;
    garbage_collectors: TelemetryGc[];
  };
  players?: TelemetryPlayer[];
  worlds?: TelemetryWorld[];
}

export interface TelemetryData {
  server: ServerRow;
  permissions: Permissions;
  telemetry: TelemetryInfo;
  sampled_at: string | null;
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
  active_alerts?: ActiveAlert[];
  telemetry?: TelemetryInfo;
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
  before: string;
  after: string;
  excluded_dirs: string[];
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

export interface PlayerSession {
  joined: string | null;
  joined_ts: number;
  left: string | null;
  left_ts: number | null;
  duration_seconds: number;
  active: boolean;
  source: string;
}

export interface PlayerActivityDay {
  date: string;
  seconds: number;
}

export interface PlayerProfile {
  name: string;
  online: boolean;
  op: boolean;
  banned: boolean;
  cache_status: string;
  cache_last_seen: string;
  last_seen: string | null;
  first_seen: string | null;
  playtime_seconds: number;
  session_count: number;
  current_session_start: string | null;
  current_session_seconds: number | null;
  ping_ms?: number | null;
  sessions: PlayerSession[];
  activity: PlayerActivityDay[];
}

export interface PlayersData {
  server: ServerRow;
  permissions: Permissions;
  stats: Stats;
  online: PlayerRef[];
  banned: BannedPlayer[];
  ops: string[];
  profiles?: PlayerProfile[];
  tracking?: { retention_days: number; oldest_session: string | null };
  telemetry_available?: boolean;
  whitelist?: { name: string; uuid?: string | null }[];
  ip_bans?: { ip: string; reason?: string; source?: string; created?: string | null; expires?: string | null }[];
  whitelist_enabled?: boolean | null;
}

export interface FileEntry {
  name: string;
  path: string;
  type: 'dir' | 'file';
  size_bytes: number;
  modified_at: string;
  editable_hint: boolean;
}

export interface FilesListing {
  path: string;
  parent: string | null;
  entries: FileEntry[];
  truncated: boolean;
  limits: { text_bytes: number; upload_bytes: number };
}

export interface FileContent {
  path: string;
  contents: string;
  size_bytes: number;
  modified_at: string;
}

export interface HostData {
  sampled_at: string;
  host: {
    cpu_percent: number;
    cpu_cores_logical: number | null;
    cpu_cores_physical: number | null;
    cpu_freq_mhz: number | null;
    load_avg: number[] | null;
    mem_total: number | null;
    mem_used: number | null;
    mem_percent: number | null;
    swap_percent: number | null;
    disk_path: string | null;
    disk_total: number | null;
    disk_used: number | null;
    disk_free: number | null;
    disk_percent: number | null;
    disk_read_bytes: number | null;
    disk_write_bytes: number | null;
    disk_read_count: number | null;
    disk_write_count: number | null;
    net_bytes_sent: number | null;
    net_bytes_recv: number | null;
    net_packets_sent: number | null;
    net_packets_recv: number | null;
    boot_time: string | null;
    uptime_seconds: number | null;
  };
  process: {
    server_id: string;
    running: boolean;
    pid: number | null;
    cpu_percent: number | null;
    mem_bytes: number | null;
    mem_percent: number | null;
    world_name: string | null;
  };
  crafty: HostStats | null;
}

export interface BridgeStatusData extends BridgeStatus {}

export interface ScheduleItem {
  id: number;
  name: string;
  action: 'start' | 'stop' | 'restart' | 'backup' | 'command';
  command: string;
  action_id: string | null;
  interval: number;
  interval_type: string;
  start_time: string;
  cron_string: string;
  one_time: boolean;
  enabled: boolean;
  next_run: string;
  delay: number;
  parent: number | null;
  can_edit?: boolean;
  is_reaction?: boolean;
}

export interface SchedulesData {
  server: ServerRow;
  permissions: Permissions;
  running: boolean;
  schedules: ScheduleItem[];
  backup_policies: { id: string; name: string }[];
}

export interface WebhookItem {
  id: number;
  name: string;
  webhook_type: string;
  url_masked: string;
  has_url: boolean;
  bot_name: string;
  triggers: string[];
  body: string;
  color: string;
  enabled: boolean;
}

export interface WebhooksData {
  server: ServerRow;
  permissions: Permissions;
  webhooks: WebhookItem[];
  providers: string[];
  events: { id: string; variables: string[] }[];
}

export interface AccessUser {
  id: string;
  username: string;
  enabled: boolean;
  superuser: boolean;
  created: string | null;
  self: boolean;
  role_ids: number[];
  role_names: string[];
}

export interface AccessRole {
  id: number;
  name: string;
  mfa_required: boolean;
  manager: number | null;
  servers: { server_id: string; server_name: string; permissions: string }[];
}

export interface AuditEntry {
  level?: string;
  time?: string;
  log_msg?: string;
  user_name?: string;
  user_id?: number | string | null;
  server_id?: string | null;
  source_ip?: string | null;
}

export interface ApiKeyRecord {
  id: number;
  name: string;
  created: string | null;
  full_access: boolean;
  server_permissions: string;
  crafty_permissions: string;
}

export interface TotpMethod {
  id: string;
  name: string;
}

export interface PasskeyRecord {
  id: string;
  name: string;
  device_type: string;
  backed_up: boolean;
  created_at: string | null;
  last_used_at: string | null;
}

export interface SecurityData {
  user: { id: string; username: string; superuser: boolean };
  api_keys: ApiKeyRecord[];
  totp: TotpMethod[];
  recovery_code_count: number;
  passkeys: PasskeyRecord[];
  passkeys_enabled: boolean;
  allowed_crafty_permissions: string[];
}

export interface AccessData {
  users: AccessUser[];
  roles: AccessRole[];
  servers: { id: string; name: string; type: string }[];
  permission_bits: { index: number; name: string; label: string }[];
  session_user_id: string;
  can_manage_users?: boolean;
  can_manage_roles?: boolean;
  is_superuser?: boolean;
}

export interface UpdateTypeOption {
  id: string;
  versions: string[];
  count: number;
}

export interface UpdateCategoryOption {
  id: string;
  label: string;
  types: UpdateTypeOption[];
}

export interface UpdateData {
  server: ServerRow;
  permissions: Permissions;
  superuser: boolean;
  server_type: string;
  executable: string;
  update_watcher: boolean;
  update_available: boolean;
  updating: boolean;
  has_update_url: boolean;
  update_url_masked: string;
  update_url: string | null;
  selected: { category: string; type: string; version: string } | null;
  categories: UpdateCategoryOption[];
  cache_last_refreshed: string | null;
  has_backup_policy: boolean;
  next_check: string | null;
  online: number;
  running: boolean;
  saved?: boolean;
}

export interface SparkReport {
  url: string;
  id: string;
  created_at: string | null;
  source: string;
}

export interface SparkData {
  server: ServerRow;
  permissions: Permissions;
  available: boolean;
  source: string;
  reason: string;
  config_present: boolean;
  server_running: boolean;
  running: boolean;
  active: {
    started_at: string;
    timeout_seconds: number;
    elapsed_seconds: number;
    remaining_seconds: number;
    wrapping_up: boolean;
  } | null;
  reports: SparkReport[];
  external_notice: string;
}

export interface PluginJar {
  filename: string;
  name: string;
  version: string;
  api_version: string | null;
  main: string;
  description: string;
  authors: string[];
  website: string;
  size_bytes: number;
  modified_at: string | null;
  sha512: string;
  valid: boolean;
  parse_error: string;
  compatibility: { status: string; detail: string };
}

export interface WorldInfo {
  folder: string;
  kind: string;
  default: boolean;
  size_bytes: number;
  file_count: number;
  level_dat_modified_at: string | null;
}

export interface PluginBackup {
  id: string;
  created_at: string;
  operation: string;
  summary: string;
  affected: { filename: string; existed: boolean }[];
  meta: Record<string, unknown>;
  restored_at: string | null;
}

export interface PluginsData {
  server: ServerRow;
  permissions: Permissions;
  running: boolean;
  server_version: string;
  game_version: string;
  plugins: PluginJar[];
  worlds: WorldInfo[];
  backups: PluginBackup[];
}

export interface ModrinthResult {
  project_id: string;
  slug: string;
  title: string;
  description: string;
  author: string;
  downloads: number;
  follows: number;
  categories: string[];
  server_version: string;
}

export interface ModrinthVersion {
  id: string;
  project_id: string;
  name: string;
  version_number: string;
  version_type: string;
  date_published: string;
  downloads: number;
  game_versions: string[];
  loaders: string[];
  filename: string;
  file_size: number;
  sha512: string;
}

export interface ModrinthUpdate {
  installed_filename: string;
  installed_sha512: string;
  latest: ModrinthVersion;
}

export interface IntegrationsData {
  server: { id: string; name: string };
  bridge: BridgeStatus;
  openmetrics: { name: string; path: string; scope: string }[];
  plan: { jar_detected: boolean; jars: string[]; integrated: boolean; reason: string };
  spark: { jar_detected: boolean; jars: string[]; integrated: boolean; reason: string };
  plugin_jars: string[];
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
  can_create_server?: boolean;
}

export type AppUpdateStatusValue =
  | 'idle'
  | 'checking'
  | 'up_to_date'
  | 'available'
  | 'downloading'
  | 'verifying'
  | 'restarting'
  | 'error';

export interface UpdateStatus {
  status: AppUpdateStatusValue;
  message: string;
  error: string | null;
  current_version: string;
  latest_version: string | null;
  update_available: boolean;
  release_url: string;
  releases_url: string;
  manual_update_url: string;
  tag: string | null;
  asset: string | null;
  sha256: string | null;
  size: number | null;
  published_at: string | null;
  progress: number;
  last_checked: string | null;
  checking: boolean;
  installing: boolean;
  portable: boolean;
  platform: string;
}

export interface LogLine {
  id: number;
  text: string;
  level: 'info' | 'warn' | 'error' | 'debug' | 'unknown';
}
