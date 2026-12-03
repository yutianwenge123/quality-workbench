/**
 * 本机 Ollama 的浏览器侧桥接。
 *
 * 背景：页面部署在云端时，后端的 127.0.0.1 是云容器的回环地址，永远看不到用户
 * 电脑上的 Ollama——「本机装了模型，界面却说没检测到」就是这么来的。所以：
 *
 * 1) 检测放到浏览器里做（浏览器就跑在那台电脑上）；
 * 2) 模型调用也由浏览器代转（中继），数据不出本机；
 * 3) Ollama 默认只允许 localhost 来源跨域，云端页面会被 403 拦下，因此先用
 *    no-cors 探测「服务在不在」，再引导用户放行一次来源。
 */
import { api } from './api';
import { downloadConnectorCmd } from './connectorScript';
import type { PullEvent } from './types';

export const LOCAL_HOST = 'http://127.0.0.1:11434';

export type LocalProbe = {
  /** 这台电脑上是否有人在 11434 端口应答 */
  reachable: boolean;
  /** 是否能读到接口内容（读不到通常是跨域被拒） */
  allowed: boolean;
  version: string;
  models: string[];
  host: string;
  error: string;
  /** 探测耗时，用于给用户一个「确实查过」的反馈 */
  ms: number;
  /** 浏览器是否允许当前网页访问本机网络：浏览器的本地网络访问（LNA）权限 */
  permission: LocalPermission;
};

/** granted=已允许；prompt=待用户授权；denied=被拒绝；unsupported=浏览器没这个机制 */
export type LocalPermission = 'granted' | 'prompt' | 'denied' | 'unsupported';

const EMPTY: LocalProbe = {
  reachable: false,
  allowed: false,
  version: '',
  models: [],
  host: LOCAL_HOST,
  error: '',
  ms: 0,
  permission: 'unsupported',
};

/**
 * 查询浏览器的「本地网络访问」权限。
 *
 * Chrome/Edge 从 2025 年起限制公开网页访问 127.0.0.1：即使端口开着，没拿到授权
 * 也一样是 Failed to fetch。这一步就是为了把「浏览器不让」和「根本没装」区分开。
 */
export async function localNetworkPermission(): Promise<LocalPermission> {
  try {
    const status = await (
      navigator.permissions as unknown as {
        query: (d: { name: string }) => Promise<{ state: string }>;
      }
    ).query({ name: 'local-network-access' });
    if (status.state === 'granted' || status.state === 'denied') return status.state;
    return 'prompt';
  } catch {
    return 'unsupported';
  }
}

async function timed<T>(url: string, init: RequestInit, ms: number): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), ms);
  try {
    return (await fetch(url, { ...init, signal: controller.signal })) as T;
  } finally {
    clearTimeout(timer);
  }
}

/** 本机 Ollama 探活。读得到内容 = 已放行；只连得上 = 服务在跑但跨域被拦。 */
export async function probeLocal(host = LOCAL_HOST): Promise<LocalProbe> {
  const started = performance.now();
  const base = host.replace(/\/$/, '');
  const permission = await localNetworkPermission();
  try {
    const response = await timed<Response>(`${base}/api/tags`, { cache: 'no-store' }, 2200);
    if (!response.ok) throw new Error(`本机模型服务未响应（错误码 ${response.status}），请确认本地引擎正在运行`);
    const payload = (await response.json()) as {
      models?: Array<{ name?: string }>;
    };
    let version = '';
    try {
      const v = await timed<Response>(`${base}/api/version`, { cache: 'no-store' }, 1500);
      version = ((await v.json()) as { version?: string }).version || '';
    } catch {
      /* 版本号拿不到不影响主流程 */
    }
    return {
      reachable: true,
      allowed: true,
      version,
      models: (payload.models || []).map((m) => m.name).filter(Boolean) as string[],
      host: base,
      error: '',
      ms: Math.round(performance.now() - started),
      permission,
    };
  } catch {
    /* 落到下面用 no-cors 判存在性 */
  }
  try {
    // no-cors：拿不到内容，但能确认「端口有人在听」，足以区分「没装」和「被拦」
    await timed<Response>(`${base}/api/tags`, { mode: 'no-cors', cache: 'no-store' }, 1800);
    return {
      ...EMPTY,
      reachable: true,
      host: base,
      permission,
      error: '本机 Ollama 在运行，但拒绝了当前网页的跨域请求',
      ms: Math.round(performance.now() - started),
    };
  } catch {
    return {
      ...EMPTY,
      host: base,
      permission,
      error: `连不上 ${base}`,
      ms: Math.round(performance.now() - started),
    };
  }
}

/**
 * 主动触发一次本机访问，让浏览器弹出「是否允许访问本地网络」的授权框。
 * 返回是否真的通了。
 */
export async function requestLocalAccess(host = LOCAL_HOST, ms = 4000): Promise<boolean> {
  const base = host.replace(/\/$/, '');
  try {
    await timed<Response>(`${base}/api/tags`, { cache: 'no-store' }, ms);
    return true;
  } catch {
    return false;
  }
}

/** 页面是否从本机打开（本地部署），此时后端也能直接摸到 Ollama。 */
export function isLocalPage(): boolean {
  const host = window.location.hostname;
  return host === 'localhost' || host === '127.0.0.1' || host === '::1';
}

/**
 * 用户这台电脑的系统。页面在云端时，服务端报的是容器系统（linux），
 * 拿它给 Windows 用户看安装说明肯定是错的，所以一律以浏览器为准。
 */
export function clientPlatform(): 'win32' | 'darwin' | 'linux' {
  const ua = navigator.userAgent;
  if (/Windows/i.test(ua)) return 'win32';
  if (/Mac OS X|Macintosh/i.test(ua)) return 'darwin';
  return 'linux';
}

const DOWNLOAD: Record<string, string> = {
  win32: 'https://ollama.com/download/OllamaSetup.exe',
  darwin: 'https://ollama.com/download/Ollama-darwin.zip',
  linux: 'https://ollama.com/install.sh',
};

const HINT: Record<string, string> = {
  win32: '双击下载的 OllamaSetup.exe → 一路「下一步」→ 装完托盘会出现羊驼图标，服务自动启动。',
  darwin: '解压后把 Ollama 拖进「应用程序」并打开一次，菜单栏出现羊驼图标即已启动。',
  linux: '在终端执行 curl -fsSL https://ollama.com/install.sh | sh，安装完会自动拉起服务。',
};

export function downloadUrl(): string {
  return DOWNLOAD[clientPlatform()] || 'https://ollama.com/download';
}

export function installHint(): string {
  return HINT[clientPlatform()] || HINT.win32;
}

/** 放行当前网页所需的命令，用户复制粘贴一次即可。 */
export function allowOriginCommand(): string {
  const origin = window.location.origin;
  return `setx OLLAMA_ORIGINS "${origin}"`;
}

export function allowOriginNote(): string {
  return `这条命令只放行 ${window.location.origin}，其他网站仍然拿不到你的本机模型。`;
}

/**
 * 生成并下载「本机模型连接器」。
 *
 * 完全在前端本地拼装（`connectorScript.ts`），不发任何网络请求：托管网关的 WAF
 * 会拦截「疑似可执行下载」（吐脚本原文、.cmd 字样、连打同一 URL 都会 403，实测），
 * 本地生成 + Blob 下载则永远可用，用户体验不变——点一下就下载。
 */
export function downloadConnector(model?: string): void {
  downloadConnectorCmd({
    base: window.location.origin,
    client: bridgeClientId(),
    code: new URLSearchParams(window.location.search).get('sharecode') || undefined,
    model: model || undefined,
  });
}

/* ------------------------------------------------------------------ */
/* 中继：后端把模型调用挂进队列，浏览器取走、直接打本机 Ollama、再回传   */
/* ------------------------------------------------------------------ */

const CLIENT_KEY = 'quality.bridge.client';
export function bridgeClientId(): string {
  let id = localStorage.getItem(CLIENT_KEY);
  if (!id) {
    id = `c${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
    localStorage.setItem(CLIENT_KEY, id);
  }
  return id;
}

type BridgeState = {
  running: boolean;
  host: string;
  model: string;
  calls: number;
  lastError: string;
};

const state: BridgeState = { running: false, host: LOCAL_HOST, model: '', calls: 0, lastError: '' };
const listeners = new Set<(s: BridgeState) => void>();
let loop: AbortController | null = null;

export function onBridgeChange(fn: (s: BridgeState) => void) {
  listeners.add(fn);
  fn({ ...state });
  return () => listeners.delete(fn);
}

function emit(patch: Partial<BridgeState>) {
  Object.assign(state, patch);
  listeners.forEach((fn) => fn({ ...state }));
}

export function bridgeSnapshot(): BridgeState {
  return { ...state };
}

/** 启动中继循环：长轮询领活 → 打本机 Ollama → 回传。 */
export function startBridge(host = LOCAL_HOST, model = '') {
  if (loop) return;
  const controller = new AbortController();
  loop = controller;
  emit({ running: true, host, model, lastError: '' });
  const clientId = bridgeClientId();

  (async () => {
    let failures = 0;
    while (!controller.signal.aborted) {
      try {
        const response = await fetch(
          `/api/model/local/relay/poll?client_id=${encodeURIComponent(clientId)}&wait=20`,
          { signal: controller.signal, cache: 'no-store' },
        );
        if (response.status === 204) {
          failures = 0;
          continue;
        }
        if (!response.ok) throw new Error(`与服务器通讯中断（错误码 ${response.status}）`);
        const job = (await response.json()) as {
          id: string;
          payload: {
            model: string;
            body?: Record<string, unknown>;
            host?: string;
            /** 后端拼好的完整请求 JSON，原样转发即可 */
            json?: string;
          };
        };
        failures = 0;
        await runJob(clientId, job, controller.signal);
      } catch (error) {
        if (controller.signal.aborted) break;
        failures += 1;
        emit({ lastError: (error as Error).message });
        // 服务端重启、网络抖动都别让循环退出：退避后再来
        await new Promise((r) => setTimeout(r, Math.min(8000, 800 * failures)));
      }
    }
    emit({ running: false });
    loop = null;
  })();
}

export function stopBridge() {
  loop?.abort();
  loop = null;
  emit({ running: false });
}

async function runJob(
  clientId: string,
  job: {
    id: string;
    payload: { model: string; body?: Record<string, unknown>; host?: string;
               json?: string },
  },
  signal: AbortSignal,
) {
  const host = (job.payload.host || state.host || LOCAL_HOST).replace(/\/$/, '');
  try {
    // 后端已经把完整请求拼成 JSON 字符串放进来，原样转发即可（两端参数口径一致）
    const body =
      typeof job.payload.json === 'string' && job.payload.json
        ? job.payload.json
        : JSON.stringify({ ...(job.payload.body || {}), model: job.payload.model, stream: false });
    const response = await fetch(`${host}/api/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body,
      signal,
    });
    if (!response.ok) {
      throw new Error(`本机模型返回了异常结果（错误码 ${response.status}），请确认本地引擎正常`);
    }
    const data = (await response.json()) as { message?: unknown };
    emit({ calls: state.calls + 1, lastError: '' });
    await api.relayResult({ client_id: clientId, id: job.id, ok: true, message: data.message });
  } catch (error) {
    await api
      .relayResult({
        client_id: clientId,
        id: job.id,
        ok: false,
        error: `${(error as Error).name}: ${(error as Error).message}`.slice(0, 500),
      })
      .catch(() => undefined);
    emit({ lastError: (error as Error).message });
  }
}

/* ------------------------------------------------------------------ */
/* 浏览器直连拉取模型（云端页面无法调用服务端的 /pull）                  */
/* ------------------------------------------------------------------ */

export async function pullLocalModel(
  host: string,
  model: string,
  onEvent: (event: PullEvent) => void,
  signal?: AbortSignal,
) {
  const base = host.replace(/\/$/, '');
  const response = await fetch(`${base}/api/pull`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ model, stream: true }),
    signal,
  });
  if (!response.ok || !response.body) {
    throw new Error(`模型下载失败（错误码 ${response.status}），请稍后重试或换一个小一些的模型`);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split('\n');
    buffer = lines.pop() || '';
    for (const line of lines) {
      if (!line.trim()) continue;
      let data: Record<string, unknown>;
      try {
        data = JSON.parse(line);
      } catch {
        continue;
      }
      if (data.error) {
        onEvent({ stage: 'error', message: String(data.error).slice(0, 300) });
        return;
      }
      const total = Number(data.total || 0);
      const completed = Number(data.completed || 0);
      onEvent({
        stage: 'progress',
        status: String(data.status || '下载中'),
        completed,
        total,
        percent: total ? Math.round((completed / total) * 1000) / 10 : null,
      });
    }
  }
  onEvent({ stage: 'done', message: `${model} 已就绪` });
}
