/**
 * 本机账号：登录 / 注册 / 退出 / 令牌。
 *
 * 这个系统是单机部署，账号存在本机 SQLite 里（见 server/auth.py）。
 * 令牌放 localStorage，所有接口请求都带上；令牌失效时统一回到登录页。
 */
export type Role = 'root' | 'user';

export type LocalUser = {
  id: string;
  username: string;
  display_name: string;
  /** root = 管理员（全部权限）；user = 普通账号（不能做改配置、删记录这类风险操作） */
  role: Role;
};

/** 是不是管理员。普通账号的按钮在界面上会被禁用，真正拦截在后端。 */
export const isAdmin = (user: LocalUser | null) => user?.role === 'root';

const TOKEN_KEY = 'quality-token';

export const getToken = () => localStorage.getItem(TOKEN_KEY) || '';

export const setToken = (token: string) => localStorage.setItem(TOKEN_KEY, token);

export const clearToken = () => localStorage.removeItem(TOKEN_KEY);

/** 界面在这里注册「被踢回登录页」的处理，避免每个请求各写一遍。 */
let onUnauthorized: (() => void) | null = null;
export const setUnauthorizedHandler = (handler: () => void) => {
  onUnauthorized = handler;
};
export const notifyUnauthorized = () => onUnauthorized?.();

async function call<T>(path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch('/api/auth' + path, {
      method: body === undefined ? 'GET' : 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(getToken()
          ? { Authorization: `Bearer ${getToken()}`, 'X-Auth-Token': getToken() }
          : {}),
      },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
  } catch {
    throw new Error('暂时连不上服务，请稍后重试。');
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401) clearToken();
    throw new Error(
      typeof data.detail === 'string' ? data.detail : '操作没成功，请重试',
    );
  }
  return data as T;
}

export async function login(username: string, password: string) {
  const result = await call<{ token: string; user: LocalUser }>('/login', {
    username,
    password,
  });
  setToken(result.token);
  return result.user;
}

export async function register(
  username: string,
  password: string,
  displayName?: string,
) {
  const result = await call<{ token: string; user: LocalUser }>('/register', {
    username,
    password,
    display_name: displayName || null,
  });
  setToken(result.token);
  return result.user;
}

/** 页面刷新后恢复登录态；令牌无效返回 null（不是错误）。 */
export async function currentUser(): Promise<LocalUser | null> {
  if (!getToken()) return null;
  try {
    const result = await call<{ user: LocalUser }>('/me');
    return result.user;
  } catch {
    clearToken();
    return null;
  }
}

export async function logout() {
  try {
    await call('/logout', {});
  } catch {
    /* 退出失败也要让本地令牌失效，避免卡在已登录状态 */
  }
  clearToken();
}
