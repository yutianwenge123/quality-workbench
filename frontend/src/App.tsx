import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  BarChart3,
  Sparkles,
  Database,
  Plus,
  MessageSquare,
  ChevronRight,
  PanelLeftClose,
  PanelLeftOpen,
  RefreshCw,
  X,
  Info,
  Factory,
  Settings2,
  Search,
  Pencil,
  Trash2,
  Gauge,
  UploadCloud,
  ShieldCheck,
  HelpCircle,
  Compass,
  LoaderCircle,
} from 'lucide-react';
import type { Dataset, Session, System, ModelCatalog } from './types';
import { api, dateLabel } from './api';
import Workbench from './pages/Workbench';
import Overview from './pages/Overview';
import Actions from './pages/Actions';
import DataImport from './pages/DataImport';
import DataCenter from './pages/DataCenter';
import FactoryManagement from './pages/FactoryManagement';
import ModelSettings from './components/ModelSettings';
import ThemeSwitcher from './components/ThemeSwitcher';
import Login from './pages/Login';
import Admin from './pages/Admin';
import LocalAccount from './components/LocalAccount';
import LocalModelWizard from './components/LocalModelWizard';
import HelpPanel from './components/HelpPanel';
import TourPanel from './components/TourPanel';
import {
  bridgeClientId,
  isLocalPage,
  localNetworkPermission,
  probeLocal,
  startBridge,
} from './localBridge';
import {
  currentUser,
  logout as localLogout,
  setUnauthorizedHandler,
  type LocalUser,
} from './auth';

const PAGES = ['overview', 'actions', 'workbench', 'data', 'import', 'factory', 'admin'] as const;

/** 数据集里存的是「结束日（不含）」，给用户看要退一天，否则会写成 10-26。
 *  注意：必须按本地日期算。用 toISOString() 会把本地零点换算成 UTC，
 *  在东八区会再退一天，页面上就少显示一天数据。 */
function lastDay(exclusive: string): string {
  const [year, month, day] = exclusive.split('-').map((part) => Number(part));
  const d = new Date(year, (month || 1) - 1, day || 1);
  d.setDate(d.getDate() - 1);
  const pad = (value: number) => String(value).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}
type Page = (typeof PAGES)[number];

function pageFromHash(): Page {
  const h = location.hash.replace('#', '');
  return (PAGES as readonly string[]).includes(h) ? (h as Page) : 'overview';
}

export default function App() {
  const [page, setPage] = useState<Page>(pageFromHash());
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [system, setSystem] = useState<System | null>(null);
  const [catalog, setCatalog] = useState<ModelCatalog | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(
    localStorage.getItem('quality-session'),
  );
  const [draftDatasetId, setDraftDatasetId] = useState<string | null>(null);
  // 从驾驶舱/质量雷达带过来的提问，交接到工作台后清空
  const [draftAsk, setDraftAsk] = useState<{
    question: string;
    product: string;
    datasetId: string;
    at: number;
  } | null>(null);
  const [collapsed, setCollapsed] = useState(false);
  const [error, setError] = useState('');
  const [checking, setChecking] = useState(false);
  const [modelOpen, setModelOpen] = useState(false);
  const [dataInfoOpen, setDataInfoOpen] = useState(false);
  const [sessionQuery, setSessionQuery] = useState('');
  const [me, setMe] = useState<LocalUser | null>(null);
  const [booting, setBooting] = useState(true);
  const [helpOpen, setHelpOpen] = useState(false);
  // 第一次进来直接给一条推荐路线：演示场景下，价值要在一分钟内被看见。
  // ?notour=1 可跳过（做截图、投屏、直接分享某一页时用）。
  const [tourOpen, setTourOpen] = useState(() => {
    if (new URLSearchParams(location.search).get('notour') === '1') return false;
    return !localStorage.getItem('quality-tour-seen');
  });
  const [wizardOpen, setWizardOpen] = useState(false);
  const [renaming, setRenaming] = useState<{ id: string; value: string } | null>(
    null,
  );
  // 失焦与回车可能同时触发提交：用 ref 保证只发一次改名请求
  const renamingRef = useRef<{ id: string; value: string } | null>(null);
  renamingRef.current = renaming;
  const onError = useCallback((message: string) => setError(message), []);
  /** 后端已不存在该会话（部署/数据库重置）：静默清空本地残留，回到新建分析状态。 */
  const onSessionLost = useCallback(() => {
    localStorage.removeItem('quality-session');
    setSessionId(null);
  }, []);
  const refreshSessions = useCallback(() => {
    api
      .sessions()
      .then(setSessions)
      .catch((e) => onError(e.message));
  }, [onError]);
  const refreshDatasets = useCallback(() => {
    api
      .datasets()
      .then(setDatasets)
      .catch((e) => onError(e.message));
  }, [onError]);
  const checkModel = useCallback(async () => {
    setChecking(true);
    try {
      const [sys, cat] = await Promise.all([
        api.system(),
        api.modelCatalog(),
      ]);
      setSystem(sys);
      setCatalog(cat);
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setChecking(false);
    }
  }, [onError]);
  // 登录态：先恢复令牌，再加载数据；没登录就不发任何业务请求
  useEffect(() => {
    let alive = true;
    currentUser()
      .then((user) => {
        if (alive) setMe(user);
      })
      .finally(() => {
        if (alive) setBooting(false);
      });
    setUnauthorizedHandler(() => setMe(null));
    return () => {
      alive = false;
    };
  }, []);
  useEffect(() => {
    if (!me) return;
    refreshDatasets();
    refreshSessions();
    checkModel();
  }, [me, refreshDatasets, refreshSessions, checkModel]);
  /** 退出：清掉本机令牌，界面回到登录页；数据还留在本机该账号目录下。 */
  const handleSignOut = useCallback(async () => {
    await localLogout();
    setMe(null);
  }, []);
  useEffect(() => {
    window.scrollTo({ top: 0 });
  }, [page]);
  useEffect(() => {
    if (error) {
      const timer = setTimeout(() => setError(''), 8500);
      return () => clearTimeout(timer);
    }
  }, [error]);
  useEffect(() => {
    const onHash = () => setPage(pageFromHash());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);
  const navigate = (p: Page) => {
    setPage(p);
    location.hash = p;
  };
  const selectSession = useCallback((id: string) => {
    setSessionId(id);
    localStorage.setItem('quality-session', id);
  }, []);
  const newSession = useCallback(() => {
    setSessionId(null);
    localStorage.removeItem('quality-session');
    setPage('workbench');
    location.hash = 'workbench';
  }, []);
  const activePreset = catalog?.presets.find((p) => p.active) || null;

  // 页面部署在云端、当前又选了本机模型时，服务端永远摸不到用户电脑上的 Ollama。
  // 这里在页面加载后自动把「浏览器中继」接上：模型调用由浏览器转发到本机。
  useEffect(() => {
    if (!activePreset || activePreset.provider !== 'ollama' || isLocalPage()) return;
    let cancelled = false;
    (async () => {
      // 本机连接器已经接管时不必再起浏览器中继（两者都挂在同一个 client_id 上）
      const state = await api.relayState(bridgeClientId()).catch(() => null);
      if (cancelled) return;
      if (state?.this_client?.online && state.this_client.agent) return;
      // 只在浏览器已经授权过本机访问时才自动重连，否则一进页面就弹权限框，很打扰
      if ((await localNetworkPermission()) !== 'granted') return;
      const probe = await probeLocal();
      if (cancelled || !probe.reachable || !probe.allowed) return;
      try {
        await api.relayRegister({
          client_id: bridgeClientId(),
          host: probe.host,
          models: probe.models,
          version: probe.version,
        });
        startBridge(probe.host, activePreset.model);
      } catch {
        /* 中继属于增强能力，接不上时保持原样，不打扰用户 */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [activePreset?.id]);
  const removeSession = useCallback(
    async (id: string) => {
      if (
        !window.confirm('删除这条分析记录？对话与结果会一起删除，且不可恢复。')
      )
        return;
      try {
        await api.deleteSession(id);
        if (sessionId === id) onSessionLost();
        refreshSessions();
      } catch (e) {
        onError((e as Error).message);
      }
    },
    [sessionId, onSessionLost, refreshSessions, onError],
  );
  const commitRename = useCallback(async () => {
    const target = renamingRef.current;
    if (!target) return;
    setRenaming(null);
    renamingRef.current = null;
    const title = target.value.trim();
    if (!title) return;
    try {
      await api.renameSession(target.id, title);
      refreshSessions();
    } catch (e) {
      onError((e as Error).message);
    }
  }, [refreshSessions, onError]);
  const visibleSessions = useMemo(() => {
    const q = sessionQuery.trim().toLowerCase();
    if (!q) return sessions;
    return sessions.filter((s) =>
      `${s.title} ${s.dataset_name || ''} ${s.scope?.product_id || ''}`
        .toLowerCase()
        .includes(q),
    );
  }, [sessions, sessionQuery]);
  // 顶栏「数据说明」讲的是当前系统里真正被分析的那份数据
  const activeDataset = useMemo(
    () => datasets.find((d) => d.id === draftDatasetId) || datasets[0] || null,
    [datasets, draftDatasetId],
  );
  // 数据来源说明：统一按产线检测台账表述，不再区分来源类型
  const dataOrigin = activeDataset
    ? '产线检测台账，按产线、批次、工序逐条归集'
    : '尚未加载数据';
  const dataBadge = activeDataset ? '检测台账' : '暂无数据';

  if (booting) {
    return (
      <div className="gate gate-boot">
        <LoaderCircle size={22} className="spin" />
      </div>
    );
  }
  // 没登录就不渲染工作台：所有数据请求都在登录之后才发
  if (!me) return <Login onSignedIn={setMe} />;
  // 普通账号能干活，但改配置、删记录这类风险操作只有管理员能做
  const canManage = me.role === 'root';
  return (
    <div className={`app-shell ${collapsed ? 'rail-collapsed' : ''}`}>
      <div className="theme-backdrop" aria-hidden="true">
        <div className="bg-art art-aurora" />
        <div className="bg-art art-nebula" />
        <div className="bg-art art-image" />
        <div className="bg-veil" />
      </div>
      <aside className="sidebar">
        <a
          className="brand"
          href="#workbench"
          onClick={() => navigate('workbench')}
        >
          <span className="brand-icon">
            <BarChart3 size={24} />
          </span>
          <div>
            <strong>
              质析<span>Quality</span>
            </strong>
            <small>制造业质量分析系统</small>
          </div>
        </a>
        <div className="nav-section-label">总览</div>
        <nav>
          <button
            className={page === 'overview' ? 'active' : ''}
            onClick={() => navigate('overview')}
            title="质量驾驶舱"
          >
            <Gauge size={18} />
            <span>质量驾驶舱</span>
            <ChevronRight size={14} />
          </button>
        </nav>
        <div className="nav-section-label">分析与处置</div>
        <nav>
          <button
            className={page === 'workbench' ? 'active' : ''}
            onClick={() => navigate('workbench')}
            title="AI 分析工作台"
          >
            <Sparkles size={18} />
            <span>AI 分析工作台</span>
            <ChevronRight size={14} />
          </button>
          <button
            className={page === 'actions' ? 'active' : ''}
            onClick={() => navigate('actions')}
            title="异常闭环"
          >
            <ShieldCheck size={18} />
            <span>异常闭环</span>
            <ChevronRight size={14} />
          </button>
        </nav>
        <div className="nav-section-label">数据</div>
        <nav>
          <button
            className={page === 'data' ? 'active' : ''}
            onClick={() => navigate('data')}
            title="数据中心"
          >
            <Database size={18} />
            <span>数据中心</span>
            <ChevronRight size={14} />
          </button>
          <button
            className={page === 'import' ? 'active' : ''}
            onClick={() => navigate('import')}
            title="数据接入"
          >
            <UploadCloud size={18} />
            <span>数据接入</span>
            <ChevronRight size={14} />
          </button>
          <button
            className={page === 'factory' ? 'active' : ''}
            onClick={() => navigate('factory')}
            title="产线与设备"
          >
            <Factory size={18} />
            <span>产线与设备</span>
            <ChevronRight size={14} />
          </button>
        </nav>
        {canManage && (
          <>
            <div className="nav-section-label">系统</div>
            <nav>
              <button
                className={page === 'admin' ? 'active' : ''}
                onClick={() => navigate('admin')}
                title="账号与权限"
              >
                <ShieldCheck size={18} />
                <span>账号与权限</span>
                <ChevronRight size={14} />
              </button>
            </nav>
          </>
        )}
        <div className="history-header">
          <span>最近分析</span>
          <button aria-label="新建分析" onClick={newSession}>
            <Plus size={16} />
          </button>
        </div>
        <button className="new-analysis" onClick={newSession}>
          <Plus size={16} />
          <span>新建分析</span>
        </button>
        {sessions.length > 3 && (
          <div className="session-search">
            <Search size={13} />
            <input
              value={sessionQuery}
              onChange={(e) => setSessionQuery(e.target.value)}
              placeholder="搜索分析记录"
              aria-label="搜索分析记录"
            />
            {sessionQuery && (
              <button
                aria-label="清空搜索"
                onClick={() => setSessionQuery('')}
              >
                <X size={12} />
              </button>
            )}
          </div>
        )}
        <div className="session-list">
          {visibleSessions.length ? (
            visibleSessions.map((s) => (
              <div
                className={`session-row ${sessionId === s.id ? 'selected' : ''}`}
                key={s.id}
                data-session-id={s.id}
              >
                {renaming?.id === s.id ? (
                  <form
                    className="session-rename"
                    onSubmit={(e) => {
                      e.preventDefault();
                      void commitRename();
                    }}
                  >
                    <input
                      autoFocus
                      aria-label="分析记录名称"
                      maxLength={80}
                      value={renaming.value}
                      onChange={(e) =>
                        setRenaming({ id: s.id, value: e.target.value })
                      }
                      onBlur={() => void commitRename()}
                      onKeyDown={(e) => {
                        if (e.key === 'Escape') {
                          renamingRef.current = null;
                          setRenaming(null);
                        }
                      }}
                    />
                  </form>
                ) : (
                  <button
                    className={sessionId === s.id ? 'selected' : ''}
                    onClick={() => {
                      selectSession(s.id);
                      navigate('workbench');
                    }}
                    onDoubleClick={() =>
                      setRenaming({ id: s.id, value: s.title })
                    }
                  >
                    <MessageSquare size={14} />
                    <div>
                      <strong>{s.title}</strong>
                      <small>
                        {dateLabel(s.updated_at)} · 产品 {s.scope.product_id}
                      </small>
                    </div>
                  </button>
                )}
                <div className="session-actions">
                  <button
                    aria-label="重命名这条分析记录"
                    title="重命名"
                    onClick={() => setRenaming({ id: s.id, value: s.title })}
                  >
                    <Pencil size={12} />
                  </button>
                  <button
                    className="danger"
                    aria-label="删除这条分析记录"
                    title={canManage ? '删除' : '当前账号不能删除分析记录'}
                    disabled={!canManage}
                    onClick={() => void removeSession(s.id)}
                  >
                    <Trash2 size={12} />
                  </button>
                </div>
              </div>
            ))
          ) : (
            <p>
              {sessions.length
                ? '没有匹配的分析记录，换个关键词试试。'
                : '分析完成后，记录会保存在这里。'}
            </p>
          )}
        </div>
        <div className="sidebar-bottom">
          <button
            className="local-model compact"
            onClick={() => setModelOpen(true)}
            title="模型设置：分析结论不依赖模型，模型只负责追问与措辞"
          >
            <span
              className={`model-orb ${system?.connection.connected ? 'connected' : ''}`}
            />
            <div>
              <strong>{activePreset?.name || '读取模型中…'}</strong>
              <small>
                {activePreset
                  ? activePreset.needs_key
                    ? activePreset.has_key
                      ? '云端模型 · 已配置'
                      : '云端模型 · 待填密钥'
                    : '本机模型 · 无需配置'
                  : ''}
              </small>
            </div>
            <Settings2 size={15} />
          </button>
          <div className="sidebar-version">
            质析工作台 <span>v{system?.version || '0.1.0'}</span>
          </div>
        </div>
      </aside>
      <div className="main-shell">
        <header className="topbar">
          <div>
            <button
              aria-label="收起或展开侧栏"
              className="icon-button"
              onClick={() => setCollapsed(!collapsed)}
            >
              {collapsed ? (
                <PanelLeftOpen size={18} />
              ) : (
                <PanelLeftClose size={18} />
              )}
            </button>
            <span>工作空间</span>
            <ChevronRight size={13} />
            <strong>
              {page === 'data'
                ? '数据中心'
                : page === 'factory'
                  ? '产线与设备'
                  : page === 'import'
                    ? '数据接入'
                    : page === 'overview'
                      ? '质量驾驶舱'
                      : page === 'actions'
                        ? '异常闭环 · 行动中心'
                        : 'AI 分析工作台'}
            </strong>
          </div>
          <div>
            <ThemeSwitcher onError={onError} />
            <span className="topbar-divider" />
            <button
              className="tour-button"
              onClick={() => setTourOpen(true)}
              title="用 3 分钟看完全流程"
            >
              <Compass size={15} />
              导览
            </button>
            <button
              className={`data-badge ${dataInfoOpen ? 'open' : ''}`}
              onClick={() => setDataInfoOpen((v) => !v)}
              aria-expanded={dataInfoOpen}
              title="当前分析所用数据的来源说明"
            >
              <i />
              {dataBadge}
              <Info size={13} />
            </button>
            <button
              className={`icon-button help-button ${helpOpen ? 'open' : ''}`}
              onClick={() => setHelpOpen(true)}
              aria-label="帮助与快捷键"
              title="帮助与快捷键"
            >
              <HelpCircle size={16} />
            </button>
            <LocalAccount user={me} onSignOut={handleSignOut} />
          </div>
        </header>
        <main>
          {page === 'overview' ? (
            <Overview
              datasets={datasets}
              onError={onError}
              refreshDatasets={refreshDatasets}
              openImport={() => navigate('import')}
              onAskAI={(product, question, datasetId) => {
                setDraftDatasetId(datasetId);
                setDraftAsk({ question, product, datasetId, at: Date.now() });
                setSessionId(null);
                localStorage.removeItem('quality-session');
                navigate('workbench');
              }}
            />
          ) : page === 'actions' ? (
            <Actions datasets={datasets} onError={onError} canManage={canManage} />
          ) : page === 'import' ? (
            <DataImport
              onError={onError}
              onImported={() => refreshDatasets()}
              openOverview={() => navigate('overview')}
              openWorkbench={() => navigate('workbench')}
            />
          ) : page === 'workbench' ? (
            <Workbench
              key={draftAsk ? `workbench-${draftAsk.at}` : 'workbench'}
              datasets={datasets}
              initialDatasetId={draftDatasetId}
              draftQuestion={draftAsk?.question || null}
              draftProduct={draftAsk?.product || null}
              system={system}
              catalog={catalog}
              sessionId={sessionId}
              selectSession={selectSession}
              newSession={newSession}
              refreshSessions={refreshSessions}
              onError={onError}
              onSessionLost={onSessionLost}
              openData={() => navigate('data')}
              openFactory={() => navigate('factory')}
              openModelSettings={() => setModelOpen(true)}
              refreshDatasets={refreshDatasets}
              onAnalysisDone={async () => {}}
            />
          ) : page === 'factory' ? (
            <FactoryManagement onError={onError} />
          ) : page === 'admin' ? (
            canManage ? (
              <Admin meId={me.id} onError={onError} />
            ) : (
              <div className="data-page">
                <div className="panel-empty">当前账号没有这个页面的访问权限。</div>
              </div>
            )
          ) : (
            <DataCenter
              datasets={datasets}
              onRefresh={refreshDatasets}
              onError={onError}
              startAnalysis={(id) => {
                setDraftDatasetId(id || null);
                newSession();
              }}
            />
          )}
        </main>
        <footer className="app-footer">
          <span>质析 · 用数据理解质量</span>
          <span>每条结论都可展开查看对应检测记录与计算口径</span>
        </footer>
      </div>
      <ModelSettings
        open={modelOpen}
        canManage={canManage}
        onClose={() => setModelOpen(false)}
        onSaved={(c) => {
          setCatalog(c);
          checkModel();
        }}
        onError={onError}
        onOpenWizard={() => {
          setModelOpen(false);
          setWizardOpen(true);
        }}
      />
      <LocalModelWizard
        open={wizardOpen}
        onClose={() => setWizardOpen(false)}
        onError={onError}
        onOpenCloud={() => {
          setWizardOpen(false);
          setModelOpen(true);
        }}
        onEnabled={(c) => {
          setCatalog(c);
          checkModel();
        }}
      />
      <TourPanel
        open={tourOpen}
        onClose={() => {
          setTourOpen(false);
          localStorage.setItem('quality-tour-seen', '1');
        }}
        onGo={(target) => {
          setTourOpen(false);
          localStorage.setItem('quality-tour-seen', '1');
          navigate(target);
        }}
      />
      <HelpPanel
        open={helpOpen}
        onClose={() => setHelpOpen(false)}
        system={system}
        loggedIn
        onOpenLogin={() => setHelpOpen(false)}
        onOpenModel={() => {
          setHelpOpen(false);
          setModelOpen(true);
        }}
      />
      {dataInfoOpen && (
        <>
          <div
            className="data-sheet-scrim"
            onClick={() => setDataInfoOpen(false)}
            aria-hidden="true"
          />
          <section className="data-sheet" role="dialog" aria-label="数据说明">
            <header>
              <h3>
                <Info size={15} />
                这份数据从哪来
              </h3>
              <button
                aria-label="关闭数据说明"
                onClick={() => setDataInfoOpen(false)}
              >
                <X size={15} />
              </button>
            </header>
            <p className="data-sheet-origin">{dataOrigin}</p>
            {activeDataset ? (
              <>
                <dl className="data-sheet-facts">
                  <div>
                    <dt>数据名称</dt>
                    <dd>
                      {activeDataset.name} · 第 {activeDataset.version} 版
                    </dd>
                  </div>
                  <div>
                    <dt>检测记录</dt>
                    <dd>{activeDataset.event_count.toLocaleString()} 条</dd>
                  </div>
                  <div>
                    <dt>时间范围</dt>
                    <dd>
                      {activeDataset.suggested_start} 至{' '}
                      {lastDay(activeDataset.suggested_end_exclusive)}
                    </dd>
                  </div>
                  <div>
                    <dt>覆盖范围</dt>
                    <dd>
                      产品 {activeDataset.products.length} · 工序{' '}
                      {activeDataset.operations.length} · 设备{' '}
                      {activeDataset.equipment.length}
                    </dd>
                  </div>
                  <div>
                    <dt>缺陷类型</dt>
                    <dd>
                      {activeDataset.defects?.length
                        ? `${activeDataset.defects.length} 类`
                        : '未填写'}
                    </dd>
                  </div>
                  <div>
                    <dt>班次</dt>
                    <dd>
                      {activeDataset.shifts?.length
                        ? activeDataset.shifts.join(' / ')
                        : '未填写'}
                    </dd>
                  </div>
                </dl>
                <div className="data-sheet-actions">
                  <button onClick={() => { setDataInfoOpen(false); navigate('import'); }}>
                    导入自己的台账
                  </button>
                  <button className="ghost" onClick={() => { setDataInfoOpen(false); navigate('data'); }}>
                    查看数据体检
                  </button>
                </div>
                <small className="data-sheet-note">
                  页面上的每个数字都能追到这份数据。换数据只要再导入一份，旧版本不会被覆盖，
                  之前的分析记录照样能复查。
                </small>
              </>
            ) : (
              <div className="data-sheet-actions">
                <button onClick={() => { setDataInfoOpen(false); navigate('import'); }}>
                  去导入数据
                </button>
              </div>
            )}
          </section>
        </>
      )}
      {error && (
        <div role="alert" className="error-toast">
          <span>{error}</span>
          <button aria-label="关闭提示" onClick={() => setError('')}>
            <X size={16} />
          </button>
        </div>
      )}
    </div>
  );
}
