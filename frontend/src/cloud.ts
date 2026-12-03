/**
 * 云服务客户端：登录、云端分析记录。
 *
 * endpoint / publishableKey 来自云服务开通时下发的 publicConfig，属于可以随前端
 * 一起发布的公开配置（真正的权限由服务端按 Origin 校验，不在这里）。
 * 应用始终用同一个 applicationId 发布，域名不会变，因此这里写死是安全的；
 * 一旦换域名发布，需要同步更新 ENDPOINT。
 */
import { createWorkBuddyCloud } from '@tencent-ai/workbuddy-cloud-sdk';

const ENDPOINT = 'https://quality-workbench-05730.app.workbuddy.host';
const OAUTH_RELAY = 'https://www.workbuddy.cn/v2/as/genie-baas/oauth';
const PUBLISHABLE_KEY =
  'wbpk_GwPE292Qm6FIkdlAyrmcRy_gqvWAKTrG23sDvmL707WmduhwvvOeNax';

export const cloud = createWorkBuddyCloud({
  endpoint: ENDPOINT,
  oauthRelayBaseUrl: OAUTH_RELAY,
  publishableKey: PUBLISHABLE_KEY,
});

/** 分析记录表：一行 = 一次完整分析，owner_id 由数据库按登录身份自动填写。 */
const RECORDS = 'analysis_records';

export type CloudUser = {
  id: string;
  name?: string;
  phone?: string;
  email?: string;
  avatarUrl?: string;
};

export type AnalysisRecord = {
  id: number;
  question: string;
  conclusion: string | null;
  dataset_name: string | null;
  product_id: string | null;
  mode: string | null;
  created_at: string;
};

export const isCloudConfigured = () => true;

/** 读取当前会话；未登录返回 null（这是正常状态，不是错误）。 */
export async function readSession() {
  const { data, error } = await cloud.auth.getSession();
  if (error) throw new Error(error.message || '登录状态读取失败');
  return data;
}

export function watchAuth(
  onChange: (user: CloudUser | null, event: string) => void,
) {
  return cloud.auth.onAuthStateChange((event, session) => {
    onChange((session?.user as CloudUser) ?? null, event);
  });
}

/** 手机号补国家码：11 位大陆号码补 +86，其余按 E.164 原样使用。 */
export function normalizePhone(raw: string): string {
  const digits = raw.replace(/[\s-]/g, '');
  if (/^1\d{10}$/.test(digits)) return `+86${digits}`;
  if (digits.startsWith('+')) return digits;
  if (/^\d{11,15}$/.test(digits)) return `+${digits}`;
  throw new Error('请填写正确的手机号（例如 13800001111）');
}

/** 发送验证码。返回的 challenge 要在提交验证码时复用，不能重新发送。 */
export async function sendCode(target: { phone?: string; email?: string }) {
  const { data, error } = await cloud.auth.signInWithOtp(
    target.phone ? { phone: target.phone } : { email: target.email as string },
  );
  if (error) throw new Error(error.message || '验证码发送失败');
  if (!data) throw new Error('验证码发送失败，请稍后重试');
  return data;
}

export async function verifyCode(
  challenge: Awaited<ReturnType<typeof sendCode>>,
  token: string,
) {
  const { data, error } = await challenge.verify({ token: token.trim() });
  if (error) throw new Error(error.message || '验证码校验失败');
  if (!data) throw new Error('验证码校验失败，请重新获取');
  return data.user as CloudUser;
}

/** 微信扫码登录：SDK 只返回要跳转的地址，由调用方导航。 */
export async function startWechatLogin() {
  const { data, error } = await cloud.auth.signInWithOAuth({
    provider: 'wechat',
    redirectTo: window.location.origin,
  });
  if (error) throw new Error(error.message || '微信登录发起失败');
  if (!data?.url) throw new Error('微信登录发起失败');
  window.location.assign(data.url);
}

/**
 * 授权回调处理：必须在路由与任何登录拦截之前执行，否则一次性 code 会被丢掉。
 * 返回 true 表示这次访问是回调，调用方不要再走普通启动流程。
 */
export async function handleOAuthCallback(): Promise<{
  handled: boolean;
  user?: CloudUser;
  error?: string;
}> {
  const url = new URL(window.location.href);
  if (!url.searchParams.has('code') && !url.searchParams.has('error')) {
    return { handled: false };
  }
  const provider = url.searchParams.get('provider');
  if (provider !== 'wechat' && provider !== 'workbuddy') {
    return { handled: false };
  }
  const handler =
    provider === 'workbuddy'
      ? cloud.auth.handleWorkBuddyCallback
      : cloud.auth.handleWechatWebCallback;
  if (typeof handler !== 'function') {
    return { handled: true, error: '当前版本暂不支持这种登录方式' };
  }
  const { data, error } = await handler.call(cloud.auth);
  if (error) return { handled: true, error: error.message };
  if (data) {
    for (const key of ['code', 'state', 'provider']) url.searchParams.delete(key);
    window.history.replaceState(
      null,
      '',
      `${url.pathname}${url.search}${url.hash}`,
    );
    return { handled: true, user: data.user as CloudUser };
  }
  return { handled: false };
}

export async function signOut() {
  const { error } = await cloud.auth.signOut();
  if (error) throw new Error(error.message || '退出登录失败');
}

export function displayName(user: CloudUser): string {
  if (user.name) return user.name;
  if (user.phone) return `用户 ${user.phone.slice(-4)}`;
  if (user.email) return user.email.split('@')[0];
  return '已登录用户';
}

export function maskAccount(user: CloudUser): string {
  if (user.phone) {
    const digits = user.phone.replace(/^\+86/, '');
    return digits.length >= 7
      ? `${digits.slice(0, 3)}****${digits.slice(-4)}`
      : user.phone;
  }
  return user.email || '';
}

/* ---------------- 云端分析记录 ---------------- */

// 表结构没有生成 TS 类型，这里用一个宽松的句柄，避免把 insert 参数推断成 never[]
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const recordsTable = () => cloud.database.from(RECORDS) as any;

export async function listRecords(limit = 30): Promise<AnalysisRecord[]> {
  const { data, error } = await recordsTable()
    .select('id, question, conclusion, dataset_name, product_id, mode, created_at')
    .order('created_at', { ascending: false })
    .limit(limit);
  if (error) throw new Error(error.message || '分析记录读取失败');
  return (data || []) as AnalysisRecord[];
}

/** 写入一条分析记录；owner_id 由服务端按登录身份填充，这里不能也不该传。 */
export async function saveRecord(record: {
  user: CloudUser;
  question: string;
  conclusion: string;
  datasetName?: string | null;
  productId?: string | null;
  mode?: string | null;
}) {
  const { error } = await recordsTable().insert({
    question: record.question.slice(0, 500),
    conclusion: record.conclusion.slice(0, 1000),
    dataset_name: record.datasetName ?? null,
    product_id: record.productId ?? null,
    mode: record.mode ?? null,
    owner_name: displayName(record.user),
  });
  if (error) throw new Error(error.message || '分析记录保存失败');
}

export async function deleteRecord(id: number) {
  const { error } = await recordsTable().delete().eq('id', id);
  if (error) throw new Error(error.message || '删除失败');
}
