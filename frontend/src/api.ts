import type {
  Dataset,
  Session,
  Scope,
  Task,
  System,
  Source,
  Preview,
  TrendPoint,
  Evidence,
  FactoryTree,
  Factory,
  FactoryDatasetResult,
  ModelCatalog,
  ModelConfigInput,
  ModelTestInput,
  ModelTestResult,
  DataHealth,
  Dashboard,
  Radar,
  Copq,
  Brief,
  Changes,
  ImportReport,
  ActionBoard,
  ActionItem,
  Alert,
  MaintenanceEvent,
  ScanResult,
  LocalModelStatus,
  RelayState,
  PullEvent,
  AdminUser,
} from './types';
import { clearToken, getToken, notifyUnauthorized } from './auth';

/** 带 HTTP 状态与业务错误码的错误，便于前端区分「会话不存在」等可自愈情况。 */
export class ApiError extends Error {
  status: number;
  code?: string;
  constructor(message: string, status: number, code?: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

export const isSessionMissing = (error: unknown) => {
  if (error instanceof ApiError)
    return error.status === 404 || error.code === 'session_not_found';
  return /会话不存在/.test((error as Error)?.message || '');
};

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  let response: Response;
  const token = getToken();
  try {
    response = await fetch('/api' + path, {
      ...options,
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}`, 'X-Auth-Token': token } : {}),
        ...options?.headers,
      },
    });
  } catch {
    throw new Error('无法连接服务，请确认系统已经启动。');
  }
  if (response.status === 401) {
    // 令牌过期或账号被清掉：清掉本地登录态，界面会回到登录页
    clearToken();
    notifyUnauthorized();
    throw new ApiError('登录状态已失效，请重新登录', 401, 'unauthorized');
  }
  if (!response.ok) {
    const data = await response
      .json()
      .catch(() => ({ detail: '服务暂时不可用' }));
    throw new ApiError(
      typeof data.detail === 'string'
        ? data.detail
        : data.detail?.map((x: { msg: string }) => x.msg).join('；') ||
            '请求失败',
      response.status,
      data.code,
    );
  }
  return response.json();
}
const post = <T>(path: string, data: unknown) =>
  request<T>(path, { method: 'POST', body: JSON.stringify(data) });

/** 文件按原始字节上传（不经 multipart，服务端自己做编码嗅探）。 */
async function upload<T>(path: string, file: File): Promise<T> {
  let response: Response;
  try {
    const token = getToken();
    response = await fetch('/api' + path, {
      method: 'POST',
      body: file,
      headers: {
        'Content-Type': 'application/octet-stream',
        ...(token ? { Authorization: `Bearer ${token}`, 'X-Auth-Token': token } : {}),
      },
    });
  } catch {
    throw new Error('无法连接服务，请确认系统已经启动。');
  }
  if (!response.ok) {
    const data = await response
      .json()
      .catch(() => ({ detail: '服务暂时不可用' }));
    throw new ApiError(
      typeof data.detail === 'string'
        ? data.detail
        : data.detail?.map((x: { msg: string }) => x.msg).join('；') ||
            '请求失败',
      response.status,
      data.code,
    );
  }
  return response.json();
}
/** 带登录态下载文件：<a href> 发不出请求头，所以先取 blob 再触发浏览器下载。 */
export async function downloadFile(path: string, fallbackName: string) {
  const token = getToken();
  let response: Response;
  try {
    response = await fetch('/api' + path, {
      headers: token ? { Authorization: `Bearer ${token}`, 'X-Auth-Token': token } : {},
    });
  } catch {
    throw new Error('无法连接服务，请确认系统已经启动。');
  }
  if (response.status === 401) {
    clearToken();
    notifyUnauthorized();
    throw new ApiError('登录状态已失效，请重新登录', 401, 'unauthorized');
  }
  if (!response.ok) throw new ApiError('下载失败，请稍后重试', response.status);
  const blob = await response.blob();
  const disposition = response.headers.get('content-disposition') || '';
  const matched = /filename\*=UTF-8''([^;]+)/i.exec(disposition) || /filename="?([^";]+)"?/i.exec(disposition);
  const name = matched ? decodeURIComponent(matched[1]) : fallbackName;
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export const api = {
  datasets: () => request<Dataset[]>('/datasets'),
  system: () => request<System>('/system'),
  sources: () => request<Source[]>('/sources'),
  sync: () => post<{ dataset: Dataset }>('/sources/demo/sync', {}),
  sessions: () => request<Session[]>('/sessions'),
  session: (id: string) => request<Session>('/sessions/' + id),
  createSession: (dataset_id: string, scope: Scope) =>
    post<Session>('/sessions', { dataset_id, ...scope }),
  ask: (id: string, question: string, mode: string) =>
    post<Task>('/sessions/' + id + '/tasks', { question, mode }),
  task: (id: string) => request<Task>('/tasks/' + id),
  preview: (id: string, page: number, product: string, operation: string) =>
    request<Preview>(
      `/datasets/${id}/preview?` +
        new URLSearchParams({
          page: String(page),
          page_size: '12',
          ...(product ? { product } : {}),
          ...(operation ? { operation } : {}),
        }),
    ),
  metrics: (id: string, scope: Scope) =>
    request<{ metrics: Evidence; trend: TrendPoint[] }>(
      `/datasets/${id}/metrics?` +
        new URLSearchParams(
          Object.fromEntries(
            Object.entries(scope).filter(([, v]) => v != null && v !== ''),
          ) as Record<string, string>,
        ),
    ),
  factoryList: () => request<Factory[]>('/factory/list'),
  factoryManualAdd: (tree: FactoryTree) =>
    post<{ created: number; factory_ids: string[] }>('/factory/manual-add', tree),
  factoryAiParse: (text: string) =>
    post<FactoryTree>('/factory/ai-parse', { text }),
  factoryAiParseAdd: (text: string, tree?: FactoryTree) =>
    post<{ created: number; factory_ids: string[]; tree: FactoryTree }>(
      '/factory/ai-parse-add',
      tree ? { text, tree } : { text },
    ),
  factoryUpdate: (id: string, entry: Factory) =>
    request<{ ok: boolean }>(`/factory/${id}`, {
      method: 'PUT',
      body: JSON.stringify(entry),
    }),
  factoryDelete: (id: string) =>
    request<{ ok: boolean }>(`/factory/${id}`, { method: 'DELETE' }),
  /** 把产线设备主数据映射成可分析的检测数据集（工序/设备映射为 S1/S2、E1/E2）。 */
  factoryDataset: (id: string) =>
    post<FactoryDatasetResult>(`/factory/${id}/dataset`, {}),
  /** 数据体检：确定性检查数据本身是否支撑得起一次可信分析。 */
  // ---------------- 异常闭环 ----------------
  scanAlerts: (id: string, days = 7) =>
    request<ScanResult>(`/datasets/${id}/scan?days=${days}`, { method: 'POST' }),
  alerts: (id: string) => request<{ alerts: Alert[] }>(`/datasets/${id}/alerts`),
  dismissAlert: (alertId: string) =>
    request<{ ok: boolean }>(`/alerts/${alertId}/dismiss`, { method: 'POST' }),
  actionBoard: (id: string) => request<ActionBoard>(`/datasets/${id}/actions`),
  createAction: (id: string, payload: Record<string, unknown>) =>
    post<ActionItem>(`/datasets/${id}/actions`, payload),
  action: (itemId: string) => request<ActionItem>(`/actions/${itemId}`),
  updateAction: (itemId: string, payload: Record<string, unknown>) =>
    request<ActionItem>(`/actions/${itemId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  addActionLog: (itemId: string, text: string) =>
    post<ActionItem>(`/actions/${itemId}/logs`, { text }),
  verifyAction: (itemId: string, days = 7) =>
    request<ActionItem>(`/actions/${itemId}/verify?days=${days}`, { method: 'POST' }),
  maintenance: (id: string) =>
    request<{ events: MaintenanceEvent[] }>(`/datasets/${id}/maintenance`),
  addMaintenance: (id: string, payload: Record<string, unknown>) =>
    post<MaintenanceEvent>(`/datasets/${id}/maintenance`, payload),
  deleteMaintenance: (recordId: string) =>
    request<{ ok: boolean }>(`/maintenance/${recordId}`, { method: 'DELETE' }),
  datasetHealth: (id: string) =>
    request<DataHealth>(`/datasets/${id}/health`),
  dashboard: (id: string, days = 14) =>
    request<Dashboard>(`/datasets/${id}/dashboard?days=${days}`),
  radar: (id: string, days = 7) =>
    request<Radar>(`/datasets/${id}/radar?days=${days}`),
  copq: (id: string, days = 14) =>
    request<Copq>(`/datasets/${id}/copq?days=${days}`),
  brief: (id: string, days = 7) =>
    request<Brief>(`/datasets/${id}/brief?days=${days}`),
  changes: (id: string, days = 21, window = 7) =>
    request<Changes>(`/datasets/${id}/changes?days=${days}&window=${window}`),
  datasetConfig: (id: string) =>
    request<{ targets: Record<string, number>; cost: Record<string, number | string | null> }>(
      `/datasets/${id}/config`,
    ),
  updateDatasetConfig: (id: string, patch: Record<string, unknown>) =>
    request<{ targets: Record<string, number>; cost: Record<string, number | string | null> }>(
      `/datasets/${id}/config`,
      { method: 'PATCH', body: JSON.stringify(patch) },
    ),
  dailyReport: (id: string, day?: string) =>
    request<{ markdown: string }>(
      `/datasets/${id}/daily-report` + (day ? `?day=${day}` : ''),
    ),
  exportCsvUrl: (id: string) => `/api/datasets/${id}/export.csv`,
  /** dryRun=true 只做体检；确认后用同样的列映射再提交一次即入库。 */
  importTable: (
    file: File,
    options: {
      dryRun?: boolean;
      name?: string;
      mapping?: Record<string, string>;
      /** 与同名数据集的最新版本合并（每天导一份当天台账时用） */
      append?: boolean;
    } = {},
  ) => {
    const params = new URLSearchParams({
      filename: file.name,
      dry_run: String(options.dryRun ?? true),
    });
    if (options.name) params.set('name', options.name);
    if (options.append) params.set('append', 'true');
    if (options.mapping && Object.keys(options.mapping).length)
      params.set('mapping', JSON.stringify(options.mapping));
    return upload<ImportReport>(`/datasets/import?${params.toString()}`, file);
  },
  renameSession: (id: string, title: string) =>
    request<Session>(`/sessions/${id}`, {
      method: 'PATCH',
      body: JSON.stringify({ title }),
    }),
  deleteSession: (id: string) =>
    request<{ ok: boolean; id: string }>(`/sessions/${id}`, { method: 'DELETE' }),
  adminUsers: () =>
    request<{ users: AdminUser[]; me: string }>('/admin/users'),
  setUserRole: (id: string, role: 'root' | 'user') =>
    request<{ user: AdminUser }>(`/admin/users/${id}`, {
      method: 'PATCH',
      body: JSON.stringify({ role }),
    }),
  deleteUser: (id: string) =>
    request<{ ok: boolean; username: string }>(`/admin/users/${id}`, { method: 'DELETE' }),
  modelCatalog: () => request<ModelCatalog>('/models/catalog'),
  saveModelSettings: (config: ModelConfigInput) =>
    post<ModelCatalog>('/model/settings', config),
  testModel: (config: ModelTestInput) =>
    post<ModelTestResult>('/model/test', config),
  localModelStatus: () => request<LocalModelStatus>('/model/local/status'),
  useLocalModel: (input: {
    model: string;
    client_id?: string;
    host?: string;
    models?: string[];
  }) =>
    post<{ ok: boolean; model: string; relay?: boolean; catalog: ModelCatalog }>(
      '/model/local/use',
      input,
    ),
  relayRegister: (input: {
    client_id: string;
    host?: string;
    models?: string[];
    version?: string;
    error?: string;
    agent?: boolean;
  }) =>
    post<{ ok: boolean; state: RelayState }>(
      '/model/local/relay',
      input,
    ),
  relayResult: (input: {
    client_id: string;
    id: string;
    ok: boolean;
    message?: unknown;
    error?: string;
  }) =>
    post<{ ok: boolean }>('/model/local/relay/result', input),
  relayState: (clientId?: string) =>
    request<RelayState>(
      '/model/local/relay/state' +
        (clientId ? `?client_id=${encodeURIComponent(clientId)}` : ''),
    ),

  relayOff: () => post<{ ok: boolean }>('/model/local/relay/off', {}),
  /**
   * 拉取本地模型：服务端用 SSE 推进度，这里逐行解析回调。
   * EventSource 不支持 POST，所以用 fetch + ReadableStream 自己读。
   */
  pullLocalModel: async (
    model: string,
    onEvent: (event: PullEvent) => void,
    signal?: AbortSignal,
  ) => {
    const token = getToken();
    const response = await fetch('/api/model/local/pull', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}`, 'X-Auth-Token': token } : {}),
      },
      body: JSON.stringify({ model }),
      signal,
    });
    if (!response.ok || !response.body) {
      throw new Error('无法开始下载，请确认服务正在运行');
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const chunks = buffer.split('\n\n');
      buffer = chunks.pop() || '';
      for (const chunk of chunks) {
        const line = chunk.split('\n').find((l) => l.startsWith('data: '));
        if (!line) continue;
        try {
          onEvent(JSON.parse(line.slice(6)) as PullEvent);
        } catch {
          /* 半截 JSON 直接跳过，下一帧会补齐 */
        }
      }
    }
  },
};
export const formatNumber = (n: number) =>
  new Intl.NumberFormat('zh-CN').format(n);
export const percent = (n: number | null | undefined) =>
  n == null ? '—' : (n * 100).toFixed(1) + '%';
export const dateLabel = (s: string) =>
  new Date(s).toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
export const displayEnd = (s: string) =>
  new Date(new Date(s + 'T00:00:00Z').getTime() - 86400000)
    .toISOString()
    .slice(0, 10);
export const exclusiveEnd = (s: string) =>
  new Date(new Date(s + 'T00:00:00Z').getTime() + 86400000)
    .toISOString()
    .slice(0, 10);
