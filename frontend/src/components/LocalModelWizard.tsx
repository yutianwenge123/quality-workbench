import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Cpu,
  Download,
  LoaderCircle,
  RefreshCw,
  Rocket,
  ShieldCheck,
  Terminal,
  X,
} from 'lucide-react';
import { api } from '../api';
import {
  allowOriginCommand,
  allowOriginNote,
  bridgeClientId,
  downloadConnector,
  downloadUrl,
  installHint,
  isLocalPage,
  probeLocal,
  pullLocalModel,
  startBridge,
  type LocalProbe,
} from '../localBridge';
import type { LocalModelStatus, ModelCatalog, PullEvent, RelayState } from '../types';

type Props = {
  open: boolean;
  onClose: () => void;
  onEnabled: (catalog: ModelCatalog) => void;
  onError: (message: string) => void;
  /** 打开「模型设置」改用云端 Key（向导里的备选路径） */
  onOpenCloud?: () => void;
};

/**
 * 阶段划分：
 * - probe         正在探测
 * - need-install  本机打开页面，但 Ollama 没启动
 * - need-bridge   云端页面，浏览器打不开本机 → 主推「本机连接器」（双向都不依赖浏览器权限）
 * - pull-cmd      选中的模型本机还没有，需要一条 ollama pull 命令
 * - choose        选模型、启用
 * - pulling / enabled
 */
type Phase =
  | 'probe'
  | 'need-install'
  | 'need-bridge'
  | 'pull-cmd'
  | 'choose'
  | 'pulling'
  | 'enabled';

const gb = (bytes?: number) => (bytes ? `${(bytes / 1024 ** 3).toFixed(1)} GB` : '');

export default function LocalModelWizard({ open, onClose, onEnabled, onError, onOpenCloud }: Props) {
  const [browser, setBrowser] = useState<LocalProbe | null>(null);
  const [server, setServer] = useState<LocalModelStatus | null>(null);
  const [relay, setRelay] = useState<RelayState | null>(null);
  const [phase, setPhase] = useState<Phase>('probe');
  const [viaConnector, setViaConnector] = useState(false);
  const [selected, setSelected] = useState('');
  const [progress, setProgress] = useState<PullEvent | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [pullCopied, setPullCopied] = useState(false);
  const abort = useRef<AbortController | null>(null);

  /** 页面在本机打开时，后端也能直接摸到 Ollama，不必走中继 */
  const localPage = isLocalPage();
  const browserSees = Boolean(browser?.reachable && browser?.allowed);
  /** 浏览器中继：页面在云端，但浏览器已被放行，直接由浏览器代转 */
  const needBridge = !localPage && browserSees && !viaConnector;
  /** 本机连接器在线（agent 进程，双向不依赖浏览器） */
  const connectorOnline = Boolean(relay?.this_client_online && relay?.this_client?.agent);

  const installed = Array.from(
    new Set([
      ...(browser?.allowed ? browser.models : []),
      ...(relay?.this_client?.online ? relay.this_client.models : []),
      ...(server?.installed_names || []),
    ]),
  );

  const scan = async () => {
    setPhase('probe');
    setError('');
    const [probe, status, state] = await Promise.all([
      probeLocal(server?.host || undefined).catch(() => null),
      api.localModelStatus().catch(() => null),
      api.relayState(bridgeClientId()).catch(() => null),
    ]);
    setBrowser(probe);
    setServer(status);
    setRelay(state);

    const meOnline = Boolean(state?.this_client_online);
    if (localPage && status?.running) {
      setViaConnector(false);
      setPhase('choose');
    } else if (!localPage && meOnline) {
      // 连接器（或已授权的浏览器中继）已经挂着：直接进入选择
      setViaConnector(Boolean(state?.this_client?.agent));
      setPhase('choose');
    } else if (!localPage && probe?.reachable && probe.allowed) {
      setViaConnector(false);
      setPhase('choose');
    } else if (localPage) {
      setPhase('need-install');
    } else {
      setPhase('need-bridge');
    }

    const pool = Array.from(
      new Set([
        ...(probe?.allowed ? probe.models : []),
        ...(state?.this_client?.online ? state.this_client.models : []),
        ...(status?.installed_names || []),
      ]),
    );
    if (!selected) {
      setSelected(
        pool[0] ||
          status?.recommended.find((m) => m.recommended)?.model ||
          status?.recommended[0]?.model ||
          'qwen2.5:1.5b',
      );
    }
  };

  useEffect(() => {
    if (!open) {
      abort.current?.abort();
      abort.current = null;
      setProgress(null);
      setError('');
      setCopied(false);
      setPullCopied(false);
      setViaConnector(false);
      setPhase('probe');
      return;
    }
    scan();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  // need-bridge 阶段持续等待连接器上线：用户双击 .cmd 后自动进入下一步
  useEffect(() => {
    if (!open || phase !== 'need-bridge') return;
    const timer = setInterval(async () => {
      try {
        const state = await api.relayState(bridgeClientId());
        setRelay(state);
        if (state.this_client_online && state.this_client?.agent) {
          setViaConnector(true);
          setPhase('choose');
        }
      } catch {
        /* 网络抖动时保持等待 */
      }
    }, 4000);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, phase]);

  if (!open) return null;

  const copyText = async (text: string, flag: (v: boolean) => void) => {
    try {
      await navigator.clipboard.writeText(text);
      flag(true);
      setTimeout(() => flag(false), 2500);
    } catch {
      setError('复制失败，请手动选中命令复制');
    }
  };

  const already = installed.includes(selected);
  const recommended = server?.recommended || [];
  const pullCommand = `ollama pull ${selected || 'qwen2.5:1.5b'}`;

  /** 取回连接器并由浏览器生成 .cmd 下载（服务端只回 base64，WAF 友好） */
  const grabConnector = async () => {
    setBusy(true);
    setError('');
    try {
      await downloadConnector(selected || undefined);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const enable = async () => {
    setBusy(true);
    setError('');
    try {
      const result = await api.useLocalModel(
        needBridge || viaConnector
          ? {
              model: selected,
              client_id: bridgeClientId(),
              host: relay?.this_client?.host || browser?.host,
              models: relay?.this_client?.models.length
                ? relay.this_client.models
                : browser?.models,
            }
          : { model: selected },
      );
      if (result.relay && needBridge) {
        await api
          .relayRegister({
            client_id: bridgeClientId(),
            host: browser?.host,
            models: browser?.models,
            version: browser?.version,
          })
          .catch(() => undefined);
        startBridge(browser?.host, selected);
      }
      onEnabled(result.catalog);
      setPhase('enabled');
    } catch (e) {
      setError((e as Error).message);
      setPhase('choose');
    } finally {
      setBusy(false);
    }
  };

  const pull = async () => {
    if (!selected) return;
    // 云端页面 + 浏览器也够不到本机（连接器在线）：拉模型只能在本机敲一条命令
    if (!localPage && !needBridge) {
      setPhase('pull-cmd');
      return;
    }
    setPhase('pulling');
    setError('');
    setProgress({ stage: 'start', message: '正在准备下载…' });
    const controller = new AbortController();
    abort.current = controller;
    try {
      if (needBridge) {
        await pullLocalModel(browser!.host, selected, (event) => {
          setProgress(event);
          if (event.stage === 'error') setError(event.message || '下载失败');
        }, controller.signal);
      } else {
        await api.pullLocalModel(
          selected,
          (event) => {
            setProgress(event);
            if (event.stage === 'error') setError(event.message || '下载失败');
          },
          controller.signal,
        );
      }
      const again = await probeLocal(browser?.host);
      setBrowser(again);
      await enable();
    } catch (e) {
      if ((e as Error).name === 'AbortError') {
        setPhase('choose');
        return;
      }
      setError((e as Error).message);
      setPhase('choose');
    } finally {
      abort.current = null;
    }
  };

  const percent = progress?.percent ?? 0;
  const showSteps =
    phase === 'need-install' ||
    phase === 'choose' ||
    phase === 'pulling' ||
    phase === 'enabled';
  const stepIndex = phase === 'need-install' ? 1 : phase === 'enabled' ? 3 : 2;

  return (
    <div className="modal-mask" role="dialog" aria-modal="true" aria-label="安装本地模型">
      <div className="modal-card wizard-card">
        <div className="modal-head">
          <h2>一键装好本地大模型</h2>
          <button onClick={onClose} aria-label="关闭">
            <X size={16} />
          </button>
        </div>
        <p className="modal-sub">
          本机模型不联网、不用密钥，数据不出这台电脑。底层用的是 Ollama 这个免费引擎，装一次就好。
        </p>

        {showSteps && (
          <ol className="wizard-steps">
            {['装引擎', '下模型', '启用'].map((label, i) => (
              <li
                key={label}
                className={stepIndex > i + 1 ? 'done' : stepIndex === i + 1 ? 'active' : ''}
              >
                <span>{stepIndex > i + 1 ? '✓' : i + 1}</span>
                {label}
              </li>
            ))}
          </ol>
        )}

        {phase === 'probe' && (
          <div className="wizard-body center">
            <LoaderCircle size={20} className="spin" />
            正在检查这台电脑上的本地引擎…
          </div>
        )}

        {/* 云端页面：浏览器不被允许访问本机。主推本机连接器——它不经过浏览器，双向都能通 */}
        {phase === 'need-bridge' && (
          <div className="wizard-body">
            <div className="wizard-note warn">
              <ShieldCheck size={14} />
              <div>
                <strong>云端网页无法直接访问你电脑上的模型</strong>
                <p>
                  浏览器出于安全会拦住「公网网页 → 127.0.0.1」的访问（点允许也常常不生效）。
                  所以换个方向：由你本机主动连云端。下载连接器、双击运行，
                  之后模型调用都在你电脑内部完成，数据不经过云端。
                </p>
              </div>
            </div>

            <div className="cmd-box">
              <div className="cmd-head">
                <Terminal size={13} />
                <span>两步完成 · 不需要装任何别的东西</span>
              </div>
              <ol className="cmd-steps">
                <li>点下面按钮下载「本机模型连接器」（一个 .cmd 文件）</li>
                <li>
                  双击运行：看到「已连上云端」即完成；之后每次分析保持它开着即可
                </li>
              </ol>
            </div>

            <div className="wizard-actions">
              <button
                className="wizard-download"
                onClick={grabConnector}
                disabled={busy}
              >
                {busy ? <LoaderCircle size={15} className="spin" /> : <Download size={15} />}
                {busy ? '正在生成…' : '下载本机连接器'}
              </button>
              <button className="secondary" onClick={() => scan()}>
                <RefreshCw size={14} />
                重新检测
              </button>
            </div>

            <div className="wizard-note">
              <LoaderCircle size={14} className="spin" />
              <div>
                <strong>
                  {connectorOnline ? '连接器已上线' : '正在等待连接器上线…'}
                </strong>
                <p>
                  双击运行后这里会自动检测到（约 2 秒内），不用点任何按钮。
                  如果连接器的窗口提示「连不上本地引擎」，先把 Ollama 打开再重新双击。
                </p>
              </div>
            </div>

            <details className="wizard-alt-details">
              <summary>另外两种选择（任选其一，不用装连接器）</summary>
              <div className="wizard-alt">
                <ul>
                  <li>
                    <b>改用云端模型</b>：选一个云端预设、填一次 Key，立即可用。
                    {onOpenCloud && (
                      <button className="linklike" onClick={onOpenCloud}>
                        去模型设置 →
                      </button>
                    )}
                  </li>
                  <li>
                    <b>本机打开系统</b>：双击项目里的 <code>start.cmd</code>，用{' '}
                    <code>127.0.0.1</code> 打开页面，本机模型直连，不需要任何授权。
                  </li>
                </ul>
                <a href={downloadUrl()} target="_blank" rel="noreferrer">
                  还没装？点这里下载安装包，一路点「下一步」就行
                </a>
                {browser?.reachable && !browser?.allowed && (
                  <div className="cmd-box" style={{ marginTop: 8 }}>
                    <div className="cmd-head">
                      <Terminal size={13} />
                      <span>进阶：放行当前网页跨域（改一次设置）</span>
                      <button onClick={() => copyText(allowOriginCommand(), setCopied)}>
                        {copied ? <Check size={13} /> : null}
                        {copied ? '已复制' : '复制命令'}
                      </button>
                    </div>
                    <code>{allowOriginCommand()}</code>
                    <p className="cmd-note">
                      改完重启引擎后点「重新检测」。{allowOriginNote()}
                    </p>
                  </div>
                )}
              </div>
            </details>
          </div>
        )}

        {phase === 'need-install' && (
          <div className="wizard-body">
            <div className="wizard-note warn">
              <AlertTriangle size={14} />
              <div>
                <strong>这台电脑上还没有运行本地引擎</strong>
                <p>
                  装过的话，多半是没启动：从开始菜单打开 Ollama，右下角出现羊驼图标
                  后再点「重新检测」。
                </p>
                <small>{installHint()}</small>
              </div>
            </div>
            <div className="wizard-actions">
              <a
                className="wizard-download"
                href={downloadUrl()}
                target="_blank"
                rel="noreferrer"
              >
                <Download size={15} />
                下载 Ollama 安装包
              </a>
              <button className="secondary" onClick={() => scan()}>
                <RefreshCw size={14} />
                重新检测
              </button>
            </div>
            <p className="wizard-fineprint">
              安装包来自 ollama.com 官方地址。装完不需要重启系统，回到这里点「重新检测」即可。
            </p>
          </div>
        )}

        {/* 连接器在线但模型还没下载：拉模型只能在本机敲一条命令 */}
        {phase === 'pull-cmd' && (
          <div className="wizard-body">
            <div className="wizard-note warn">
              <Terminal size={14} />
              <div>
                <strong>本机还没有 {selected}，需要下载一次</strong>
                <p>在你电脑上按 Win+R 输入 powershell 回车，把下面这条命令贴进去：</p>
              </div>
            </div>
            <div className="cmd-box">
              <div className="cmd-head">
                <Terminal size={13} />
                <span>粘贴到 PowerShell 运行（约几分钟，可断点续传）</span>
                <button onClick={() => copyText(pullCommand, setPullCopied)}>
                  {pullCopied ? <Check size={13} /> : null}
                  {pullCopied ? '已复制' : '复制命令'}
                </button>
              </div>
              <code>{pullCommand}</code>
              <p className="cmd-note">
                下载完成后回到这里点「重新检测」（连接器每分钟左右会自动上报最新模型列表）。
              </p>
            </div>
            <div className="wizard-actions">
              <button className="primary" onClick={() => scan()}>
                <RefreshCw size={14} />
                我已下载完成，重新检测
              </button>
            </div>
          </div>
        )}

        {phase === 'choose' && (
          <div className="wizard-body">
            <div className="wizard-note ok">
              <CheckCircle2 size={14} />
              <div>
                <strong>
                  {viaConnector
                    ? '本机模型已连通（本机连接器）'
                    : needBridge
                      ? '本机模型已连通（浏览器中继）'
                      : '本地引擎已就绪'}
                </strong>
                <p>
                  {installed.length
                    ? `这台电脑上已有 ${installed.length} 个模型：${installed.slice(0, 4).join('、')}${installed.length > 4 ? ' 等' : ''}`
                    : '还没有下载任何模型，从下面的推荐里选一个即可。'}
                </p>
                <small>
                  {viaConnector
                    ? '模型调用由本机连接器完成，数据不出本机；分析时保持连接器窗口打开。'
                    : needBridge
                      ? '模型调用由当前浏览器转到本机；分析时保持本页打开。'
                      : '模型与数据都在本机，不联网。'}
                </small>
              </div>
            </div>

            <div className="wizard-models">
              {installed.map((name) => (
                <button
                  key={name}
                  className={`wizard-model ${selected === name ? 'active' : ''}`}
                  onClick={() => setSelected(name)}
                >
                  <div>
                    <strong>
                      {name}
                      {name === installed[0] && <em>本机已有</em>}
                    </strong>
                    <span>已下载到本机，可直接使用</span>
                  </div>
                  <small>就绪</small>
                </button>
              ))}
              {recommended
                .filter((item) => !installed.includes(item.model))
                .map((item) => (
                  <button
                    key={item.model}
                    className={`wizard-model ${selected === item.model ? 'active' : ''}`}
                    onClick={() => setSelected(item.model)}
                  >
                    <div>
                      <strong>
                        {item.model}
                        {item.recommended && <em>推荐</em>}
                      </strong>
                      <span>{item.note}</span>
                    </div>
                    <small>{item.size}</small>
                  </button>
                ))}
            </div>

            <div className="wizard-actions">
              <button
                className="primary"
                onClick={already ? enable : pull}
                disabled={!selected || busy}
              >
                {busy ? (
                  <LoaderCircle size={14} className="spin" />
                ) : already ? (
                  <Rocket size={14} />
                ) : (
                  <Download size={14} />
                )}
                {already ? '用这个模型' : '下载并启用'}
              </button>
              <button className="secondary" onClick={() => scan()}>
                <RefreshCw size={14} />
                重新检测
              </button>
            </div>
          </div>
        )}

        {phase === 'pulling' && (
          <div className="wizard-body">
            <div className="wizard-progress">
              <div className="wizard-progress-head">
                <strong>{selected}</strong>
                <span>{percent ? `${percent}%` : '准备中…'}</span>
              </div>
              <div className="wizard-bar">
                <i style={{ width: `${Math.min(100, percent)}%` }} />
              </div>
              <small>
                {progress?.status || '正在下载'}
                {progress?.total ? ` · ${gb(progress.completed)} / ${gb(progress.total)}` : ''}
              </small>
            </div>
            {error && (
              <div className="wizard-note warn">
                <AlertTriangle size={14} />
                <div>
                  <strong>下载失败</strong>
                  <p>{error}</p>
                </div>
              </div>
            )}
            <p className="wizard-fineprint">
              下载期间不要关闭本页；中断后重新点「下载并启用」会断点续传。
            </p>
            <div className="wizard-actions">
              <button
                className="secondary"
                onClick={() => {
                  abort.current?.abort();
                  setPhase('choose');
                }}
              >
                取消下载
              </button>
            </div>
          </div>
        )}

        {phase === 'enabled' && (
          <div className="wizard-body center">
            <CheckCircle2 size={26} className="ok-icon" />
            <strong>已经切换到本地模型 {selected}</strong>
            <p className="wizard-fineprint">
              {viaConnector
                ? '现在回工作台提问即可：分析请求会经本机连接器跑你电脑上的模型，数据不出本机。'
                : needBridge
                  ? '现在回工作台提问即可：浏览器会把模型调用转给本机，保持本页打开。'
                  : '现在回到分析工作台提问就行，全部在这台电脑上算，不联网、不消耗任何额度。'}
            </p>
            <div className="wizard-actions">
              <button className="primary" onClick={onClose}>
                <Cpu size={14} />
                开始使用
              </button>
            </div>
          </div>
        )}

        {error && phase !== 'pulling' && (
          <p className="wizard-error" onClick={() => onError(error)}>
            {error}
          </p>
        )}
      </div>
    </div>
  );
}
