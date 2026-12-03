import { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  ExternalLink,
  Gift,
  KeyRound,
  LoaderCircle,
  PlugZap,
  Save,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
  Zap,
} from 'lucide-react';
import { api } from '../api';
import { bridgeClientId, downloadConnector, isLocalPage } from '../localBridge';
import type { ModelCatalog, ModelPreset, RelayState } from '../types';

type Props = {
  open: boolean;
  /** 改模型配置是风险操作：普通账号只能看当前用的是哪个模型 */
  canManage: boolean;
  onClose: () => void;
  onSaved: (catalog: ModelCatalog) => void;
  onError: (message: string) => void;
  /** 打开「一键安装本地模型」向导（只在选中本地预设时出现） */
  onOpenWizard?: () => void;
};

const TIER_WEIGHT: Record<string, number> = {
  free: 0,
  free_quota: 1,
  trial: 2,
  paid: 3,
};

const sortPresets = (presets: ModelPreset[]) =>
  [...presets].sort(
    (a, b) =>
      (TIER_WEIGHT[a.tier] ?? 9) - (TIER_WEIGHT[b.tier] ?? 9) ||
      (a.priority ?? 0) - (b.priority ?? 0),
  );

const tierClass = (preset: ModelPreset) =>
  preset.tier === 'free'
    ? 'badge-free'
    : preset.tier === 'free_quota'
      ? 'badge-quota'
      : preset.tier === 'trial'
        ? 'badge-trial'
        : 'badge-paid';

const flagText = (preset: ModelPreset) =>
  preset.tier === 'free'
    ? '免费'
    : preset.tier === 'free_quota'
      ? '免费额度'
      : preset.tier === 'trial'
        ? '赠送额度'
        : '';

const hostOf = (url: string) => {
  try {
    return new URL(url).host.replace(/^www\./, '');
  } catch {
    return url;
  }
};

export default function ModelSettings({
  open,
  canManage,
  onClose,
  onSaved,
  onError,
  onOpenWizard,
}: Props) {
  const [catalog, setCatalog] = useState<ModelCatalog | null>(null);
  const [selected, setSelected] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(
    null,
  );
  const [relay, setRelay] = useState<RelayState | null>(null);

  useEffect(() => {
    if (!open) return;
    setResult(null);
    setApiKey('');
    setLoading(true);
    api
      .modelCatalog()
      .then((c) => {
        setCatalog(c);
        setSelected(c.active);
      })
      .catch((e) => onError((e as Error).message))
      .finally(() => setLoading(false));
    // 页面在云端时，本地预设能不能用取决于中继在不在线，先把状态拿回来
    api
      .relayState(bridgeClientId())
      .then(setRelay)
      .catch(() => setRelay(null));
  }, [open, onError]);

  const presets = useMemo(
    () => sortPresets(catalog?.presets || []),
    [catalog?.presets],
  );
  const freePresets = presets.filter((p) => p.tier_group === 'free');
  const paidPresets = presets.filter((p) => p.tier_group !== 'free');

  if (!open) return null;

  const preset = presets.find((p) => p.id === selected) || null;
  const needsKey = !!preset?.needs_key;
  const isFreeQuota = preset?.tier === 'free_quota';
  const isTrial = preset?.tier === 'trial';
  const canTest = !!preset && (!needsKey || !!apiKey.trim() || preset.has_key);

  const select = (id: string) => {
    setSelected(id);
    setApiKey('');
    setResult(null);
  };

  const test = async () => {
    if (!preset) return;
    setTesting(true);
    setResult(null);
    try {
      const r = await api.testModel({
        preset: preset.id,
        api_key: apiKey || undefined,
      });
      setResult({
        ok: r.ok,
        text: r.ok
          ? `${r.name} 连接成功 · 模型 ${r.model} · ${r.latency_ms}ms${
              r.reply ? ` · 返回：${r.reply}` : ''
            }`
          : `${r.name} 连接失败：${r.message}`,
      });
    } catch (e) {
      setResult({ ok: false, text: (e as Error).message });
    } finally {
      setTesting(false);
    }
  };

  const save = async () => {
    if (!preset) return;
    setSaving(true);
    try {
      const c = await api.saveModelSettings({
        preset: preset.id,
        api_key: apiKey || undefined,
      });
      setCatalog(c);
      setApiKey('');
      setResult({ ok: true, text: `已切换到「${preset.name}」，立即生效` });
      onSaved(c);
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const clearKey = async () => {
    if (!preset) return;
    setSaving(true);
    try {
      const c = await api.saveModelSettings({
        preset: preset.id,
        clear_key: true,
      });
      setCatalog(c);
      setApiKey('');
      setResult({ ok: true, text: `已清除「${preset.name}」的密钥` });
      onSaved(c);
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const renderItem = (p: ModelPreset) => (
    <button
      key={p.id}
      type="button"
      className={`preset-item ${selected === p.id ? 'selected' : ''} ${
        p.tier_group === 'free' ? 'free-model' : ''
      }`}
      onClick={() => select(p.id)}
    >
      <div className="preset-main">
        <div className="preset-title">
          {flagText(p) && (
            <span className={`preset-flag ${p.tier_group === 'free' ? 'is-free' : 'is-trial'}`}>
              <Gift size={10} />
              {flagText(p)}
            </span>
          )}
          <strong>{p.name}</strong>
          <span className={`preset-badge ${tierClass(p)}`}>{p.badge}</span>
        </div>
        <small className="preset-model">
          {p.model}
          {p.model_verified ? (
            <span className="verified">已实测</span>
          ) : (
            <span className="unverified">模型名待验证</span>
          )}
        </small>
      </div>
      <div className="preset-state">
        {p.active && <span className="active-tag">当前生效</span>}
        {p.needs_key ? (
          p.has_key ? (
            <span className="key-chip ok">
              <KeyRound size={11} />
              {p.api_key_masked}
            </span>
          ) : (
            <span className="key-chip">
              <KeyRound size={11} />
              未填密钥
            </span>
          )
        ) : (
          <span className="key-chip ok">
            <Sparkles size={11} />
            免密钥
          </span>
        )}
      </div>
    </button>
  );

  return (
    <div
      className="modal-mask"
      role="dialog"
      aria-modal="true"
      aria-label="模型设置"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-card wide">
        <div className="modal-head">
          <h2>模型设置 · 云端模型目录</h2>
          <button aria-label="关闭" onClick={onClose}>
            <X size={18} />
          </button>
        </div>
        <p className="modal-sub">
          选一个模型就行，服务地址和模型名会自动填好。密钥只保存在系统服务端的本地配置里，不会写进网页，也不会发给第三方。
        </p>

        {loading ? (
          <div className="modal-loading">
            <LoaderCircle size={16} className="spin" /> 正在读取模型目录…
          </div>
        ) : (
          <>
            {!!freePresets.length && (
              <div className="free-strip">
                <div className="free-strip-head">
                  <Zap size={13} />
                  免费可用 · {freePresets.length} 个
                  <span className="free-strip-tip">不花钱先跑通</span>
                </div>
                <div className="free-strip-chips">
                  {freePresets.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      className={`free-chip ${selected === p.id ? 'on' : ''}`}
                      onClick={() => select(p.id)}
                    >
                      <strong>{p.name}</strong>
                      <em>{p.tier === 'free' ? '免密钥' : '免费额度'}</em>
                    </button>
                  ))}
                  {catalog?.cloud_free_ids?.length ? (
                    <span className="free-strip-note">
                      云端免费额度仍需注册领取密钥（云端没有免密钥直连）
                    </span>
                  ) : null}
                </div>
              </div>
            )}

            <div className="preset-list">
              {!!freePresets.length && (
                <div className="preset-group">
                  <Gift size={12} />
                  免费可用（本地免 Key / 云端免费额度）
                </div>
              )}
              {freePresets.map(renderItem)}
              {!!paidPresets.length && (
                <div className="preset-group paid">
                  <KeyRound size={12} />
                  付费与赠送额度（按量计费）
                </div>
              )}
              {paidPresets.map(renderItem)}
            </div>

            {preset && (
              <div className="preset-detail">
                {preset.provider === 'ollama' && onOpenWizard && (
                  <div className="local-wizard-entry">
                    <div>
                      <strong>还没装本地模型？</strong>
                      <span>
                        {canManage
                          ? '点一下，下载 → 安装 → 拉模型 → 启用，全程不用命令行。'
                          : '安装或切换本地模型属于系统配置，当前账号不能操作。'}
                      </span>
                    </div>
                    <button
                      onClick={onOpenWizard}
                      disabled={!canManage}
                      title={canManage ? '' : '当前账号不能安装本地模型'}
                    >
                      <Zap size={14} />
                      一键安装
                    </button>
                  </div>
                )}
                {preset.provider === 'ollama' && !isLocalPage() && (
                  <div className={`relay-strip ${relay?.online ? 'on' : 'off'}`}>
                    <span className="relay-dot" />
                    <div>
                      <strong>
                        {relay?.online
                          ? `本机中继在线（${relay.agent ? '连接器' : '浏览器'}）`
                          : '本机中继离线'}
                      </strong>
                      <p>
                        {relay?.online
                          ? '模型调用会转给你这台电脑上的 Ollama，「测试连接」和真实分析走同一条路。'
                          : '云端服务端连不到你电脑上的 127.0.0.1。先运行「本机模型连接器」，本机模型才有回路。'}
                      </p>
                    </div>
                    {!relay?.online && (
                      <button
                        className="wizard-download"
                        onClick={async () => {
                          try {
                            await downloadConnector(preset.model);
                          } catch (e) {
                            onError((e as Error).message);
                          }
                        }}
                      >
                        <Download size={14} />
                        下载连接器
                      </button>
                    )}
                  </div>
                )}
                <div className="detail-row">
                  <span>服务地址</span>
                  <code>{preset.base_url}</code>
                </div>
                <div className="detail-row">
                  <span>模型名</span>
                  <code>{preset.model}</code>
                </div>
                {preset.free_note && (
                  <div className="detail-row">
                    <span>计费</span>
                    <em>{preset.free_note}</em>
                  </div>
                )}
                {preset.note && (
                  <div className="detail-row">
                    <span>说明</span>
                    <em>{preset.note}</em>
                  </div>
                )}

                {(isFreeQuota || isTrial) && preset.signup_url && (
                  <div className={`signup-guide ${isFreeQuota ? 'free' : 'trial'}`}>
                    <div className="signup-head">
                      <Gift size={13} />
                      {isFreeQuota ? '免费额度怎么领' : '新用户赠送额度'}
                    </div>
                    <p>{preset.signup_hint}</p>
                    <a
                      href={preset.signup_url}
                      target="_blank"
                      rel="noreferrer noopener"
                    >
                      前往 {hostOf(preset.signup_url)} 注册（无需充值）
                      <ExternalLink size={12} />
                    </a>
                  </div>
                )}

                {needsKey ? (
                  <label className="key-field">
                    密钥
                    <input
                      type="password"
                      autoComplete="off"
                      placeholder={
                        preset.has_key
                          ? `已保存 ${preset.api_key_masked}，留空则不修改`
                          : `粘贴 ${preset.name} 的密钥`
                      }
                      value={apiKey}
                      onChange={(e) => setApiKey(e.target.value)}
                    />
                  </label>
                ) : (
                  <div className="free-hint">
                    <Sparkles size={13} />
                    {isLocalPage()
                      ? '完全免费 · 不用注册、不用密钥。本机装好本地引擎（Ollama）就能直接分析。'
                      : '免 Key、完全免费，但云端页面需要「本机模型连接器」把调用转回你电脑（见上方中继状态）。'}
                  </div>
                )}

                {needsKey && (
                  <div className="signup-steps">
                    注册领密钥 → 粘贴到上面 → 点「测试连接」→「保存并启用」
                  </div>
                )}
              </div>
            )}

            {result && (
              <div className={`test-result ${result.ok ? 'ok' : 'fail'}`}>
                {result.ok ? (
                  <CheckCircle2 size={15} />
                ) : (
                  <AlertTriangle size={15} />
                )}
                <span>{result.text}</span>
                {!result.ok && preset?.provider === 'ollama' && onOpenWizard && canManage && (
                  <button className="inline-link" onClick={onOpenWizard}>
                    去修好它
                  </button>
                )}
              </div>
            )}

            <div className="modal-actions">
              {needsKey && preset?.has_key && (
                <button
                  type="button"
                  className="ghost danger"
                  onClick={clearKey}
                  disabled={saving || testing}
                >
                  <Trash2 size={14} />
                  清除 Key
                </button>
              )}
              <button
                type="button"
                className="secondary"
                onClick={test}
                disabled={testing || saving || !canTest || !canManage}
                title={
                  !canManage
                    ? '当前账号不能测试模型连接'
                    : canTest
                      ? '真的发一条消息，确认这个模型能用'
                      : '请先填写密钥'
                }
              >
                {testing ? (
                  <LoaderCircle size={15} className="spin" />
                ) : (
                  <PlugZap size={15} />
                )}
                测试连接
              </button>
              <button
                type="button"
                onClick={save}
                disabled={saving || testing || !preset || !canManage}
                title={canManage ? '' : '当前账号不能修改模型配置'}
              >
                {saving ? (
                  <LoaderCircle size={15} className="spin" />
                ) : (
                  <Save size={15} />
                )}
                保存并启用
              </button>
            </div>
            <div className="modal-foot">
              <ShieldCheck size={13} />
              当前生效：{presets.find((p) => p.active)?.name || '—'} ·{' '}
              {catalog?.active_model || '—'}
              {!canManage && '（当前账号只能查看）'}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
