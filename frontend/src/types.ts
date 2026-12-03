export type Dataset = {
  id: string;
  name: string;
  version: number;
  simulated: boolean;
  source_key: string;
  event_count: number;
  first_attempt_count: number;
  retest_count: number;
  start_date: string;
  end_date: string;
  reference_date: string;
  suggested_start: string;
  suggested_end_exclusive: string;
  products: string[];
  operations: string[];
  equipment: string[];
  /** 可选质量维度：旧快照可能没有 */
  defects?: string[];
  shifts?: string[];
  created_at: string;
  /** 仅自定义产线生成的数据集有：规范编码 → 用户自己的工序/设备名 */
  mapping?: FactoryMapping | null;
};
export type Scope = {
  product_id: string;
  start_date: string;
  end_date_exclusive: string;
  operation_id?: string | null;
};
export type Session = {
  id: string;
  title: string;
  dataset_id: string;
  dataset_name: string;
  dataset_version: number;
  scope: Scope;
  updated_at: string;
  tasks?: Task[];
};
export type MetricRow = {
  group_value: string;
  current_inspected: number;
  current_passed: number;
  current_yield: number | null;
  previous_yield: number | null;
  delta_pp: number | null;
};
export type Document = {
  evidence_id: string;
  title: string;
  version: string;
  content: string;
  section: string;
};
export type Evidence = {
  evidence_id?: string;
  scope?: Scope & { group_by: string; equipment_id?: string };
  rows?: MetricRow[];
  documents?: Document[];
  status: string;
};
export type Trace = {
  event: string;
  name?: string;
  arguments?: Record<string, string>;
  requested_tools?: string[];
  status?: string;
  error_type?: string;
  message?: string;
};
export type Task = {
  id: string;
  session_id: string;
  question: string;
  mode: 'ollama' | 'offline' | 'cloud';
  model?: string | null;
  prior_task_id?: string;
  status: string;
  message: string;
  events: Trace[];
  evidence: Evidence[];
  created_at: string;
  started_at?: string;
  finished_at?: string;
  calls?: number;
  rounds?: number;
  stop_reason?: string;
  report?: string;
};
export type System = {
  version: string;
  model: string;
  provider: 'ollama' | 'cloud';
  preset?: string | null;
  preset_name?: string | null;
  reference_date?: string;
  connection: { connected: boolean; message?: string; provider?: string };
  storage: string;
};
export type ModelTier = 'free' | 'free_quota' | 'trial' | 'paid';
export type ModelPreset = {
  id: string;
  name: string;
  provider: 'ollama' | 'cloud';
  base_url: string;
  model: string;
  needs_key: boolean;
  tier: ModelTier;
  tier_label: string;
  tier_group: 'free' | 'paid';
  free: boolean;
  free_no_key: boolean;
  free_note: string;
  badge: string;
  verified: string;
  model_verified: boolean;
  note: string;
  docs: string;
  signup_url: string;
  signup_hint: string;
  has_key: boolean;
  api_key_masked: string;
  ready: boolean;
  active: boolean;
  priority: number;
};
export type ModelCatalog = {
  active: string;
  active_model: string;
  provider: 'ollama' | 'cloud';
  needs_key: boolean;
  has_key: boolean;
  free_ids: string[];
  free_count: number;
  cloud_free_ids: string[];
  disclaimer: string;
  presets: ModelPreset[];
};
export type ModelConfigInput = {
  preset: string;
  api_key?: string | null;
  clear_key?: boolean;
};
export type ModelTestInput = {
  preset?: string;
  api_key?: string | null;
  base_url?: string | null;
  model?: string | null;
};
export type ModelTestResult = {
  ok: boolean;
  preset: string;
  name: string;
  provider: string;
  model: string | null;
  latency_ms: number;
  message: string;
  reply?: string;
};
export type Source = { id: string; name: string; status: string; kind: string };
export type Preview = {
  rows: Record<string, string | number>[];
  total: number;
  page: number;
  page_size: number;
};
export type TrendPoint = {
  event_date: string;
  operation_id: string;
  inspected: number;
  passed: number;
  yield: number;
};
export type FactoryProcess = {
  id?: string;
  process_name?: string | null;
  process_desc?: string | null;
  inspect_items: string[];
  normal_threshold: Record<string, string>;
};
export type FactoryDevice = {
  id?: string;
  device_name?: string | null;
  device_model?: string | null;
  device_id?: string | null;
  device_brand?: string | null;
  process_list: FactoryProcess[];
};
export type FactoryStation = {
  id?: string;
  station_name?: string | null;
  device_list: FactoryDevice[];
};
export type FactoryLine = {
  id?: string;
  line_name?: string | null;
  line_type?: string | null;
  work_station_list: FactoryStation[];
};
export type Factory = {
  id?: string;
  factory_name?: string | null;
  factory_address?: string | null;
  additional_note?: string;
  production_line_list: FactoryLine[];
};
export type FactoryTree = {
  factory_list: Factory[];
  additional_note?: string;
};
/** 自定义产线 → 检测数据集的映射结果 */export type FactoryMapping = {
  operations: Record<string, string>;
  equipment: Record<string, string>;
  products: Record<string, string>;
  abnormal: { operation_id: string; equipment_id: string };
  skipped_operations: number;
  skipped_equipment: number;
  note: string;
};
export type FactoryDatasetResult = {
  dataset: Dataset;
  mapping: FactoryMapping;
  simulated: boolean;
  note: string;
};
/** 数据体检：单条检查结论 */
export type HealthCheck = {
  id: string;
  name: string;
  /** pass | warn | fail */
  status: string;
  detail: string;
  hint: string;
  count: number;
};
export type DataHealth = {
  dataset_id: string;
  score: number;
  grade: string;
  summary: string;
  checks: HealthCheck[];
  /** 质量信号（非数据错误）：明显偏低的产品/工序/设备组合 */
  insights: { title: string; detail: string; hint: string }[];
  stats: {
    events: number;
    first_events: number;
    days: number;
    units: number;
    span_days: number;
    products: number;
    operations: number;
  };
  daily: {
    event_date: string;
    inspected: number;
    passed: number;
    yield: number | null;
  }[];
  coverage: { product_id: string; operation_id: string; events: number }[];
};

// ---------------- 质量驾驶舱 / 质量雷达 / 数据接入 ----------------
export type DefectItem = {
  defect: string;
  failures: number;
  share: number;
  cumulative_share: number;
};
export type DimRow = {
  group_value: string;
  inspected: number;
  passed: number;
  yield: number | null;
  previous_inspected: number;
  previous_yield: number | null;
  delta_pp: number | null;
  /** 统计口径：置信区间、显著性与对整体良率的贡献度 */
  ci_low?: number | null;
  ci_high?: number | null;
  p_value?: number | null;
  significant?: boolean;
  comparable?: boolean;
  sample_note?: string;
  contribution_pp?: number;
  rate_effect_pp?: number;
  mix_effect_pp?: number;
};
export type SpcPoint = {
  event_date: string;
  inspected: number;
  passed: number;
  yield: number | null;
  p: number | null;
  ucl: number | null;
  lcl: number | null;
  sigma: number | null;
  small_sample: boolean;
};
export type SpcResult = {
  points: SpcPoint[];
  center: number | null;
  violations: { date: string; rule: string; value: number; limit: number; direction: string }[];
  note: string;
};
/** 工序间流转：逃逸 = 前道判合格、后道判不合格；漏判 = 前道判不合格、后道判合格 */
export type EscapePair = {
  from: string;
  to: string;
  throughput: number;
  escaped: number;
  escaped_rate: number | null;
  missed: number;
  missed_rate: number | null;
};
export type EscapeAnalysis = {
  operations: string[];
  pairs: EscapePair[];
  detected: { operation_id: string; failures: number }[];
  total_escaped: number;
  total_missed: number;
  note: string;
};
/** 质量目标（数据集级配置，可为空） */
export type QualityTarget = {
  fpy?: number | null;
  rty?: number | null;
} | null;
export type ProductInsight = {
  product_id: string;
  label: string;
  inspected: number;
  passed: number;
  fpy: number | null;
  previous_fpy: number | null;
  delta_pp: number | null;
  fail_rate: number | null;
  /** 工序 FPY 连乘（近似口径） */
  rty: number | null;
  rty_operations: { operation_id: string; fpy: number; inspected: number }[];
  /** 件级首轮直通（精确口径）：一次做对的件数 / 投产件数 */
  rty_unit: number | null;
  first_pass_units: number;
  recovered_units: number;
  recovery_rate: number | null;
  multi_operation_units: number;
  escape: EscapeAnalysis;
  target: QualityTarget;
  retest_rate: number | null;
  retest_count: number;
  units: number;
  days: number;
  defects: DefectItem[];
  operations: DimRow[];
  equipment: DimRow[];
  shifts: DimRow[];
  trend: { event_date: string; inspected: number; passed: number; yield: number | null }[];
  spc: SpcResult;
  /** 本期 vs 上一等长周期的两比例检验 */
  significance?: Significance;
  ci?: [number, number];
  /** 对整体良率拖累最大的工序（归因） */
  attribution?: AttributionRow[];
};
export type Dashboard = {
  dataset_id: string;
  dataset_name: string;
  simulated: boolean;
  window: { start_date: string; end_date_exclusive: string; days: number };
  products: ProductInsight[];
  overall: { inspected: number; passed: number; fpy: number | null };
  campaign_target: { fpy?: number | null; rty?: number | null };
  cost: { unit_cost: number | null; rework_cost: number | null; currency: string };
  dimensions: {
    products: string[];
    operations: string[];
    equipment: string[];
    defects: string[];
    shifts: string[];
  };
  has_defect_dimension: boolean;
};
export type CopqItem = {
  product_id: string;
  label: string;
  failed_units: number;
  retests: number;
  scrap_cost: number | null;
  rework_cost: number | null;
  total: number | null;
  baseline_total: number | null;
  excess_cost: number | null;
};
export type Copq = {
  dataset_id: string;
  window: { start_date: string; end_date_exclusive: string };
  currency: string;
  configured: boolean;
  items: CopqItem[];
  total: number | null;
  excess_total: number | null;
  note: string;
};
export type ChangeAlignment = {
  product: string;
  date: string;
  before_yield: number | null;
  after_yield: number | null;
  delta_pp: number | null;
  p_value: number | null;
  before_n: number;
  after_n: number;
  events: MaintenanceEvent[];
};
export type ChangeEvent = MaintenanceEvent & {
  before: { start: string; end: string; inspected: number; passed: number; yield: number | null };
  after: { start: string; end: string; inspected: number; passed: number; yield: number | null };
  delta_pp: number | null;
  p_value: number | null;
  significant: boolean;
  verdict: string;
  verdict_label: string;
};
export type Changes = {
  dataset_id: string;
  events: ChangeEvent[];
  changepoints: ChangeAlignment[];
  alignments: ChangeAlignment[];
  window_days: number;
  note: string;
};
export type BriefCard = {
  product_id: string;
  label: string;
  fpy: number | null;
  target: number | null;
  gap_pp: number | null;
  inspected: number;
  failed: number;
  top_drags: { group_value: string; contribution_pp: number; delta_pp: number; significant: boolean }[];
};
export type Brief = {
  dataset_id: string;
  day: string;
  window: { start_date: string; end_date_exclusive: string };
  cards: BriefCard[];
  signals: { high: number; medium: number; low: number; summary: string };
  top_signals: { id: string; severity: string; title: string; action: string; loss: number | null; product: string | null }[];
  actions: {
    open: number;
    overdue: number;
    items: { id: string; title: string; owner: string | null; due_date: string; status: string; overdue: boolean }[];
  };
  estimated_loss: number | null;
  note: string;
};
export type RadarFinding = {
  id: string;
  severity: 'high' | 'medium' | 'low';
  severity_label: string;
  category: string;
  title: string;
  detail: string;
  action: string;
  question: string | null;
  product?: string | null;
  dimension?: string | null;
  group_value?: string | null;
  tested?: boolean;
  p_value?: number | null;
  delta_pp?: number | null;
  /** 估算金额（需配置单件成本） */
  loss?: number | null;
  q_value?: number | null;
  fdr_note?: string | null;
};
export type Radar = {
  dataset_id: string;
  window: { start_date: string; end_date_exclusive: string };
  findings: RadarFinding[];
  counts: { high: number; medium: number; low: number };
  summary: string;
  note: string;
  fdr?: { tested: number; q: number; demoted: number; note: string } | null;
  estimated_loss?: number | null;
  currency?: string;
};
export type ImportStats = {
  rows: number;
  valid: number;
  invalid: number;
  first_attempts?: number;
  retests?: number;
  products?: string[];
  operations?: string[];
  equipment?: string[];
  defects?: string[];
  shifts?: string[];
  date_min?: string | null;
  date_max?: string | null;
};
export type ImportIssue = {
  row: number;
  level: string;
  message: string;
  unit_id?: string;
  product_id?: string;
};
export type ImportReport = {
  ok: boolean;
  filename: string;
  encoding: string;
  delimiter?: string;
  headers: string[];
  mapping: Record<string, string>;
  missing_required: string[];
  message: string;
  issues: ImportIssue[];
  issue_summary?: { error: number; truncated: boolean };
  preview: Record<string, string>[];
  stats: ImportStats & { rows: number; valid: number; invalid: number };
  dataset?: Dataset;
  dry_run?: boolean;
  duplicated?: boolean;
};

// ---------------- 统计推断 ----------------
export type Significance = {
  diff_pp: number | null;
  z: number | null;
  p_value: number | null;
  significant: boolean;
  comparable: boolean;
  note: string;
};
export type AttributionRow = {
  group_value: string;
  contribution_pp: number;
  rate_effect_pp: number;
  mix_effect_pp: number;
  delta_pp: number | null;
  significant: boolean;
  inspected: number;
  yield: number | null;
};

// ---------------- 异常闭环 ----------------
export type Alert = {
  id: string;
  dataset_id: string;
  signature: string;
  severity: 'high' | 'medium' | 'low';
  category: string;
  title: string;
  detail: string;
  action: string;
  question: string | null;
  first_seen: string;
  last_seen: string;
  hit_count: number;
  state: 'new' | 'converted' | 'dismissed';
  action_item_id: string | null;
};
export type ScanResult = {
  scanned: number;
  created: number;
  refreshed: number;
  alerts: Alert[];
  counts: { high: number; medium: number; low: number };
  summary: string;
};
export type ActionLog = {
  id: string;
  item_id: string;
  at: string;
  author: string | null;
  kind: string;
  text: string;
};
export type VerifyResult = {
  checked_at: string;
  baseline_yield: number | null;
  current_yield: number | null;
  delta_pp: number | null;
  p_value: number | null;
  significant: boolean;
  current_inspected: number;
  baseline_inspected: number;
  disposition: 'improved' | 'unchanged' | 'worse' | 'insufficient';
  disposition_label: string;
};
export type ActionItem = {
  id: string;
  dataset_id: string;
  dataset_name: string | null;
  signature: string | null;
  title: string;
  detail: string | null;
  severity: 'high' | 'medium' | 'low';
  category: string;
  product: string | null;
  dimension: string | null;
  group_value: string | null;
  owner: string | null;
  team: string | null;
  due_date: string | null;
  status: 'open' | 'analyzing' | 'acting' | 'verifying' | 'closed';
  status_label: string;
  root_cause: string | null;
  containment: string | null;
  corrective: string | null;
  baseline: {
    window?: { start: string; end: string; days: number };
    inspected?: number;
    passed?: number;
    yield?: number | null;
    ci?: [number, number];
  };
  verify: VerifyResult | null;
  disposition: string | null;
  created_at: string;
  updated_at: string;
  closed_at: string | null;
  overdue?: boolean;
  logs?: ActionLog[];
};
export type ActionBoard = {
  columns: Record<string, ActionItem[]>;
  labels: Record<string, string>;
  total: number;
  overdue: ActionItem[];
  open_count: number;
};
export type MaintenanceEvent = {
  id: string;
  dataset_id: string;
  equipment_id: string;
  event_date: string;
  kind: string;
  note: string | null;
  created_at: string;
};

export type LocalModelOption = {
  model: string;
  size: string;
  note: string;
  recommended?: boolean;
};

/** 中继状态：浏览器中继与「本机模型连接器」共用一套上报协议。 */
export type RelayState = {
  client_id: string | null;
  model: string | null;
  host: string | null;
  online: boolean;
  /** 启用中继的那台机器上有哪些模型（向导据此列出可选模型） */
  models?: string[];
  version?: string;
  /** true = 本机连接器（.cmd 进程），false = 浏览器中继 */
  agent?: boolean;
  this_client_online?: boolean;
  this_client?: {
    online: boolean;
    models: string[];
    host: string;
    version: string;
    agent: boolean;
    error?: string | null;
  };
};

export type LocalModelStatus = {
  platform: string;
  host: string;
  cli_installed: boolean;
  running: boolean;
  error: string | null;
  models: Array<{ name: string; size?: number }>;
  installed_names: string[];
  active_model: string;
  active_ready: boolean;
  provider?: 'ollama' | 'cloud';
  download_url: string;
  install_hint: string;
  recommended: LocalModelOption[];
};

export type PullEvent = {
  stage: 'start' | 'progress' | 'done' | 'error';
  status?: string;
  completed?: number;
  total?: number;
  percent?: number | null;
  message?: string;
  models?: string[];
};

/** 管理员看到的账号条目（不含口令信息）。 */
export type AdminUser = {
  id: string;
  username: string;
  display_name: string;
  role: 'root' | 'user';
  created_at: string;
  has_data: boolean;
};
