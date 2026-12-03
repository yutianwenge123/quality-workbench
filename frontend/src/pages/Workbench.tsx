import { useEffect, useRef, useState } from 'react';
import {
  ArrowUp,
  ArrowUpRight,
  Sparkles,
  ShieldCheck,
  CalendarDays,
  Database,
  CircleHelp,
  Bot,
  UserRound,
  LoaderCircle,
  Plus,
  ChevronDown,
  Focus,
  TrendingDown,
  Layers,
  CheckCircle2,
  AlertTriangle,
} from 'lucide-react';
import type {
  Dataset,
  Scope,
  System,
  Factory,
  ModelCatalog,
  FactoryMapping,
} from '../types';
import { displayEnd, exclusiveEnd, formatNumber, dateLabel, api } from '../api';
import { useConversation } from '../hooks/useConversation';
import EvidenceView from '../components/EvidenceView';
import RunningCard from '../components/RunningCard';

const hostOf = (url?: string) => {
  try {
    return new URL(url || '').host.replace(/^www\./, '') || '官网';
  } catch {
    return '官网';
  }
};

// 日期工具：统一按 UTC 处理 YYYY-MM-DD，避免时区把日期拨偏一天
const DAY_MS = 86400000;
const toISO = (d: Date) => d.toISOString().slice(0, 10);
const addDays = (iso: string, n: number) =>
  toISO(new Date(new Date(`${iso}T00:00:00Z`).getTime() + n * DAY_MS));

type Props = {
  datasets: Dataset[];
  initialDatasetId: string | null;
  /** 从质量雷达/驾驶舱跳转过来时预填的问题与产品 */
  draftQuestion?: string | null;
  draftProduct?: string | null;
  system: System | null;
  catalog: ModelCatalog | null;
  sessionId: string | null;
  selectSession: (id: string) => void;
  newSession: () => void;
  refreshSessions: () => void;
  onError: (message: string) => void;
  onSessionLost: () => void;
  openData: () => void;
  openFactory: () => void;
  openModelSettings: () => void;
  refreshDatasets: () => void;
  /** 一轮分析完成时上报一次，用于把结论存进云端记录 */
  onAnalysisDone?: (payload: {
    taskId: string;
    question: string;
    conclusion: string;
    datasetName?: string | null;
    productId?: string | null;
    mode?: string | null;
  }) => void;
};

export default function Workbench({
  datasets,
  initialDatasetId,
  draftQuestion,
  draftProduct,
  system,
  catalog,
  sessionId,
  selectSession,
  newSession,
  refreshSessions,
  onError,
  onSessionLost,
  openData,
  openFactory,
  openModelSettings,
  refreshDatasets,
  onAnalysisDone,
}: Props) {
  const [datasetId, setDatasetId] = useState(initialDatasetId || '');
  const [scope, setScope] = useState<Scope>(() => {
    // 默认取最近 7 天，数据集加载完成后会被其建议区间覆盖
    const day = 86400000;
    const today = new Date();
    const start = new Date(today.getTime() - 6 * day);
    return {
      product_id: 'A',
      start_date: start.toISOString().slice(0, 10),
      end_date_exclusive: new Date(today.getTime() + day).toISOString().slice(0, 10),
      operation_id: null,
    };
  });
  const [question, setQuestion] = useState(draftQuestion || '');
  const [mode, setMode] = useState('ollama');
  const [modeTouched, setModeTouched] = useState(false);
  const [source, setSource] = useState<'sample' | 'custom'>('sample');
  const [factories, setFactories] = useState<Factory[]>([]);
  const [factoryId, setFactoryId] = useState('');
  const [mapping, setMapping] = useState<FactoryMapping | null>(null);
  const [extraDatasets, setExtraDatasets] = useState<Dataset[]>([]);
  const [scopeOpen, setScopeOpen] = useState(false);
  const [sourceBusy, setSourceBusy] = useState(false);
  const [sourceNote, setSourceNote] = useState('');
  // 跟随后端生效预设，用户手动切换后不再覆盖
  useEffect(() => {
    if (!modeTouched && catalog?.active) setMode(catalog.active);
  }, [catalog?.active, modeTouched]);
  const modePreset = catalog?.presets.find((p) => p.id === mode) || null;
  const modeBlocked = !!modePreset && !modePreset.ready;
  useEffect(() => {
    api.factoryList().then(setFactories).catch(() => {});
  }, []);
  const { session, send, busy } = useConversation(
    sessionId,
    selectSession,
    refreshSessions,
    onError,
    onSessionLost,
  );
  const content = useRef<HTMLDivElement>(null);
  const allDatasets = [
    ...datasets,
    ...extraDatasets.filter((d) => !datasets.some((x) => x.id === d.id)),
  ];
  /** 项目自带样本数据 vs 用户数据（产线生成 / 接口推入） */
  const isBuiltIn = (d: Dataset) => d.source_key === 'demo-inspections-v1';
  const sampleDatasets = allDatasets.filter(isBuiltIn);
  const customDatasets = allDatasets.filter((d) => !isBuiltIn(d));
  const sourceDatasets = source === 'custom' ? customDatasets : sampleDatasets;
  // 只有真的存在另一路数据时，才值得让用户切「数据源」
  const hasSourceChoice = factories.length > 0 || customDatasets.length > 0;
  const dataset =
    sourceDatasets.find((d) => d.id === datasetId) || sourceDatasets[0];
  useEffect(() => {
    if (!datasets.length || sessionId) return;
    // 数据源单选与数据集下拉必须一致：按选中的数据集反推来源
    const wanted = allDatasets.find((d) => d.id === (initialDatasetId || datasetId));
    const nextSource: 'sample' | 'custom' =
      wanted && !isBuiltIn(wanted) ? 'custom' : 'sample';
    setSource(nextSource);
    const pool = nextSource === 'custom' ? customDatasets : sampleDatasets;
    const pick =
      wanted && pool.some((d) => d.id === wanted.id) ? wanted : pool[0];
    if (!pick) return;
    if (pick.id !== datasetId || initialDatasetId) {
      setDatasetId(pick.id);
      setScope({
        product_id:
          draftProduct && pick.products.includes(draftProduct)
            ? draftProduct
            : pick.products[0],
        start_date: pick.suggested_start,
        end_date_exclusive: pick.suggested_end_exclusive,
        operation_id: null,
      });
    }
  }, [datasets, initialDatasetId]);
  useEffect(() => {
    if (session) {
      setDatasetId(session.dataset_id);
      setScope(session.scope);
    }
  }, [session?.id]);
  // 滚动策略：分析中保持输入框可见（滚到底），出结果时滚到这一轮的开头，
  // 否则长结论会被顶出视区，看到的是卡片底部那一截。
  const scrolledTask = useRef<string | null>(null);
  // 结果比一屏长时给一个明确的「还有内容」提示，
  // 否则表格刚好在输入框上沿被切断，看起来像内容丢了一半。
  const [moreBelow, setMoreBelow] = useState(false);
  const syncMore = () => {
    const box = content.current;
    if (!box) return;
    setMoreBelow(box.scrollHeight - box.scrollTop - box.clientHeight > 24);
  };
  useEffect(() => {
    const box = content.current;
    const tasks = session?.tasks;
    if (!box || !tasks?.length) {
      setMoreBelow(false);
      return;
    }
    const last = tasks[tasks.length - 1];
    if (last.status === 'queued' || last.status === 'running') {
      box.scrollTo({ top: box.scrollHeight, behavior: 'smooth' });
      setTimeout(syncMore, 420);
      return;
    }
    if (scrolledTask.current === last.id) return;
    scrolledTask.current = last.id;
    const el = box.querySelector<HTMLElement>(`[data-answer="${last.id}"]`);
    if (!el) {
      box.scrollTo({ top: box.scrollHeight, behavior: 'smooth' });
      setTimeout(syncMore, 420);
      return;
    }
    const offset =
      el.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop - 10;
    box.scrollTo({ top: Math.max(0, offset), behavior: 'smooth' });
    setTimeout(syncMore, 420);
  }, [session?.tasks]);
  const chooseDataset = (id: string) => {
    const d = allDatasets.find((x) => x.id === id);
    if (!d) return;
    setDatasetId(id);
    setScope({
      product_id: d.products[0],
      start_date: d.suggested_start,
      end_date_exclusive: d.suggested_end_exclusive,
      operation_id: null,
    });
  };
  /** 把产线设备主数据生成/复用为可分析的检测数据集，并切到该数据集。 */
  const loadFactoryDataset = async (id: string) => {
    if (!id) {
      setMapping(null);
      setSourceNote('');
      return;
    }
    setSourceBusy(true);
    setSourceNote('');
    try {
      const r = await api.factoryDataset(id);
      setMapping(r.mapping);
      setExtraDatasets((prev) => [
        ...prev.filter((d) => d.id !== r.dataset.id),
        r.dataset,
      ]);
      setDatasetId(r.dataset.id);
      setScope({
        product_id: r.dataset.products[0] || 'A',
        start_date: r.dataset.suggested_start,
        end_date_exclusive: r.dataset.suggested_end_exclusive,
        operation_id: null,
      });
      setSourceNote(
        `已生成数据集「${r.dataset.name}」：${formatNumber(r.dataset.event_count)} 条检测记录`,
      );
      refreshDatasets();
    } catch (e) {
      setMapping(null);
      onError((e as Error).message);
    } finally {
      setSourceBusy(false);
    }
  };

  /** 切换数据源：数据集会变，已绑定范围的会话需要先新建。 */
  const changeSource = (next: 'sample' | 'custom') => {
    if (next === source) return;
    if (sessionId) newSession();
    setSource(next);
    setMapping(null);
    setSourceNote('');
    if (next === 'sample') {
      setFactoryId('');
      if (sampleDatasets[0]) chooseDataset(sampleDatasets[0].id);
    }
    if (next === 'custom') {
      if (factories.length === 1) {
        setFactoryId(factories[0].id!);
        void loadFactoryDataset(factories[0].id!);
      } else if (customDatasets[0]) {
        chooseDataset(customDatasets[0].id);
      }
    }
  };

  const ask = async (text = question) => {
    if (!text.trim() || busy || !dataset || modeBlocked) return;
    const ok = await send(dataset.id, scope, text.trim(), mode);
    if (ok) setQuestion('');
  };
  // 日期可选范围：开始/结束都只能落在数据覆盖范围内，且区间 1—31 天，
  // 从控件上直接限定，不再让用户选完才被报错。
  const dataMin = dataset?.start_date || '';
  const dataMax = dataset?.end_date || '';
  const spanCap = addDays(scope.start_date, 30); // 含当天共 31 天
  const endMax = dataMax && dataMax < spanCap ? dataMax : spanCap;
  const changeStart = (value: string) => {
    if (!value) return;
    let start = value;
    if (dataMin && start < dataMin) start = dataMin;
    if (dataMax && start > dataMax) start = dataMax;
    const cap = dataMax && dataMax < addDays(start, 30) ? dataMax : addDays(start, 30);
    let endIncl = displayEnd(scope.end_date_exclusive);
    if (endIncl < start) endIncl = start;
    if (endIncl > cap) endIncl = cap;
    setScope({
      ...scope,
      start_date: start,
      end_date_exclusive: exclusiveEnd(endIncl),
    });
  };
  const changeEnd = (value: string) => {
    if (!value) return;
    let v = value;
    if (v < scope.start_date) v = scope.start_date;
    if (v > endMax) v = endMax;
    setScope({ ...scope, end_date_exclusive: exclusiveEnd(v) });
  };
  const tasks = session?.tasks || [];
  // 追问话术不再写死「E2 设备」：从证据里取实际下降最多的那一项，换产线也不会说错名字
  const abnormalRows = tasks
    .flatMap((t) => t.evidence)
    .flatMap((e) => (e.rows || []).map((r) => ({ ...r, scope: e.scope })))
    .filter((r) => (r.delta_pp ?? 0) < 0)
    .sort((a, b) => (a.delta_pp ?? 0) - (b.delta_pp ?? 0)) as Array<{
    group_value?: string;
    delta_pp?: number | null;
    scope?: { group_by?: string };
  }>;
  const abnormal = abnormalRows.length > 0;
  const focusValue = abnormalRows[0]?.group_value || '';
  const focusLabel = focusValue || '该维度';
  const running = tasks.find((t) => ['queued', 'running'].includes(t.status));
  // 每轮分析完成上报一次（同一 task 只报一次），由上层决定是否存进云端记录
  const reported = useRef<Set<string>>(new Set());
  useEffect(() => {
    const finished = tasks.filter(
      (t) => t.status === 'completed' && !reported.current.has(t.id),
    );
    if (!finished.length) return;
    finished.forEach((t) => {
      reported.current.add(t.id);
      const taskScope = (t as unknown as { scope?: { product_id?: string } })
        .scope;
      onAnalysisDone?.({
        taskId: t.id,
        question: t.question,
        conclusion: t.message || '',
        datasetName: dataset?.name,
        productId: taskScope?.product_id ?? scope.product_id,
        mode: t.mode,
      });
    });
  }, [tasks, dataset?.name, scope.product_id, onAnalysisDone]);
  // 服务重启会把进行中的分析标记为「已中断」：与其让用户发现后再点重发，
  // 这里自动把同一个问题重发一次（每个任务只自动补一次），过程无感。
  const autoRetried = useRef<Set<string>>(new Set());
  useEffect(() => {
    const last = tasks[tasks.length - 1];
    if (!last || last.status !== 'interrupted' || busy || !dataset) return;
    if (autoRetried.current.has(last.id)) return;
    autoRetried.current.add(last.id);
    void send(dataset.id, scope, last.question, last.mode || mode);
  }, [tasks, busy, dataset, scope, mode, send]);
  return (
    <div className="workbench-page">
      <div className="page-title-row">
        <div>
          <div className="eyebrow">分析工作台</div>
          <h1>
            AI 分析工作台<span className="tag">可以像同事一样追问</span>
          </h1>
          <p>问一句「为什么降了」，系统会查数据、逐层拆到工序和设备，并给出能核对的依据。</p>
        </div>
        <button className="secondary" onClick={newSession}>
          <Plus size={16} />
          新建分析
        </button>
      </div>
      {/* 会话开始后范围已经锁定：收成一行，把纵向空间全部让给分析结果 */}
      <section className={`scope-panel ${sessionId && !scopeOpen ? 'is-collapsed' : ''}`}>
        {sessionId && !scopeOpen ? (
          <div className="scope-compact">
            <span className="scope-compact-label">
              <Focus size={14} />
              分析范围
            </span>
            <span className="scope-compact-facts">
              <b>{dataset?.name || '数据集'}</b>
              <i>·</i>
              产品 {scope.product_id}
              <i>·</i>
              {scope.operation_id || '全部工序'}
              <i>·</i>
              {scope.start_date} 至 {displayEnd(scope.end_date_exclusive)}
            </span>
            <button className="scope-compact-btn" onClick={() => setScopeOpen(true)}>
              展开
            </button>
            <button className="scope-compact-btn ghost" onClick={newSession}>
              <Plus size={12} />
              新建分析
            </button>
          </div>
        ) : (
          <>
        <div className="scope-top">
          <span>
            <Focus size={15} />
            分析范围
          </span>
          <small>
            {sessionId
              ? '这次分析已经锁定数据和范围；要换范围，新建一次分析'
              : '先圈定时间、产品和工序，再提问'}
          </small>
        </div>
        {/* 数据来源条：数据集不再做成「只有一个选项的下拉框」 */}
        <div className="scope-source">
          <span className="scope-source-orb real">
            <Database size={15} />
          </span>
          <div className="scope-source-text">
            <strong>{dataset?.name || '正在加载数据集…'}</strong>
            <small>
              {dataset
                ? `${formatNumber(dataset.event_count)} 条检测记录 · ${
                    dataset.suggested_start
                  } 至 ${displayEnd(dataset.suggested_end_exclusive)} · 产线台账`
                : '请稍候'}
            </small>
          </div>
          {sourceDatasets.length > 1 ? (
            <label className="scope-source-switch">
              切换
              <select
                aria-label="选择数据集"
                disabled={!!sessionId}
                value={dataset?.id || ''}
                onChange={(e) => chooseDataset(e.target.value)}
              >
                {sourceDatasets.map((d) => (
                  <option value={d.id} key={d.id}>
                    {d.name} · 第 {d.version} 版
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <span className="scope-source-hint">
              目前只有这一份 ·{' '}
              <button type="button" onClick={openFactory}>
                再建一份
              </button>
            </span>
          )}
        </div>
        <div className="scope-fields">
          {dataset && dataset.products.length > 1 ? (
            <label>
              产品
              <select
                disabled={!!sessionId}
                value={scope.product_id}
                onChange={(e) =>
                  setScope({ ...scope, product_id: e.target.value })
                }
              >
                {dataset.products.map((p) => (
                  <option key={p} value={p}>
                    {mapping?.products?.[p]
                      ? `${mapping.products[p]}（${p}）`
                      : `产品 ${p}`}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <div className="scope-static">
              产品
              <span>
                {mapping?.products?.[scope.product_id] || `产品 ${scope.product_id}`}
                <em>数据集只含 1 个产品，无需选择</em>
              </span>
            </div>
          )}
          <label>
            工序
            <select
              disabled={!!sessionId}
              value={scope.operation_id || ''}
              onChange={(e) =>
                setScope({ ...scope, operation_id: e.target.value || null })
              }
            >
              <option value="">全部工序</option>
              {(dataset?.operations || []).map((p) => (
                <option value={p} key={p}>
                  {p} 工序
                  {mapping?.operations?.[p] ? ` · ${mapping.operations[p]}` : ''}
                </option>
              ))}
            </select>
          </label>
          <label className="date-field">
            开始日期
            <input
              aria-label="开始日期"
              disabled={!!sessionId}
              type="date"
              min={dataMin || undefined}
              max={dataMax || undefined}
              value={scope.start_date}
              onChange={(e) => changeStart(e.target.value)}
            />
          </label>
          <label className="date-field">
            结束日期（含当天）
            <input
              aria-label="结束日期"
              disabled={!!sessionId}
              type="date"
              min={scope.start_date}
              max={endMax}
              value={displayEnd(scope.end_date_exclusive)}
              onChange={(e) => changeEnd(e.target.value)}
            />
            <small className="date-hint">一次最长 31 天，已自动限定可选范围</small>
          </label>
        </div>
        {hasSourceChoice && (
        <div className="source-switch">
          <span className="subtle">
            <Database size={13} />
            用哪份数据
          </span>
          <div className="source-options">
            <label className={source === 'sample' ? 'active' : ''}>
              <input
                type="radio"
                name="source"
                value="sample"
                checked={source === 'sample'}
                onChange={() => changeSource('sample')}
              />
              用系统内已有台账
            </label>
            <label
              className={`${source === 'custom' ? 'active' : ''} ${
                !factories.length && !customDatasets.length ? 'disabled' : ''
              }`}
              title={
                !factories.length && !customDatasets.length
                  ? '还没有自己的产线，先到「产线与设备」把车间建起来'
                  : undefined
              }
            >
              <input
                type="radio"
                name="source"
                value="custom"
                checked={source === 'custom'}
                disabled={!factories.length && !customDatasets.length}
                onChange={() => changeSource('custom')}
              />
              用我的台账数据
              {!factories.length && !customDatasets.length && (
                <small>（未录入）</small>
              )}
            </label>
          </div>
          {source === 'custom' && (
            <select
              value={factoryId}
              onChange={(e) => {
                setFactoryId(e.target.value);
                loadFactoryDataset(e.target.value);
              }}
              disabled={!factories.length || sourceBusy}
            >
              <option value="">全部厂房（{factories.length}）</option>
              {factories.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.factory_name || '未命名'}
                </option>
              ))}
            </select>
          )}
          {source === 'custom' && !factories.length && (
            <span className="subtle">
              尚未录入产线数据，请先到
              <button type="button" className="link-button" onClick={openFactory}>
                「产线与设备」
              </button>
              录入。
            </span>
          )}
          {source === 'custom' && sourceBusy && (
            <span className="source-busy">
              <LoaderCircle size={12} className="spin" />
              正在按产线结构生成台账快照…
            </span>
          )}
          {source === 'custom' && !sourceBusy && mapping && (
            <div className="source-map">
              <span className="source-map-title">名称对照</span>
              {Object.entries(mapping.operations).map(([code, label]) => (
                <span className="map-chip" key={code}>
                  <b>{code}</b>
                  {label}
                </span>
              ))}
              {Object.entries(mapping.equipment).map(([code, label]) => (
                <span className="map-chip" key={code}>
                  <b>{code}</b>
                  {label}
                </span>
              ))}
              {sourceNote && <em className="source-note">{sourceNote}</em>}
            </div>
          )}
          {source === 'custom' &&
            !sourceBusy &&
            !mapping &&
            factories.length > 0 && (
              <span className="subtle">
                选好厂房，系统会按这套结构生成一份可分析的台账快照，工序和设备名称都会对上。
              </span>
            )}
        </div>
        )}
          </>
        )}
      </section>
      <div className="workspace-columns">
        <section className="conversation-panel">
          <div className="panel-heading">
            <h2>
              <Sparkles size={16} />
              智能质量分析
            </h2>
            <span className="subtle">
              <i className="status-dot" />
              结论都附数据依据
            </span>
          </div>
          <div className="conversation-body">
          <div className="conversation-scroll" ref={content} onScroll={syncMore}>
            {!tasks.length && !busy ? (
              <div className="welcome-state">
                <div className="welcome-icon">
                  <Sparkles size={29} />
                  <span />
                </div>
                <h2>让每一次质量变化，都有据可循</h2>
                <p>
                  告诉我你关心的问题，我会查询数据、逐层排查异常，
                  <br />
                  并为你整理可核验的分析结果。
                </p>
                <div className="suggestion-grid">
                  <button
                    onClick={() =>
                      ask(
                        `${scope.start_date}到${displayEnd(scope.end_date_exclusive)}，${scope.product_id} 产品各工序一次通过率为什么下降？请继续排查异常设备。`,
                      )
                    }
                  >
                    <TrendingDown size={19} />
                    <strong>排查质量下降</strong>
                    <span>定位异常工序与设备</span>
                    <ArrowUpRight size={15} />
                  </button>
                  <button
                    onClick={() =>
                      ask(
                        `分析 ${scope.product_id} 产品 ${scope.start_date} 到 ${displayEnd(scope.end_date_exclusive)} 各工序一次通过率，比较前一等长周期。`,
                      )
                    }
                  >
                    <Layers size={19} />
                    <strong>对比工序表现</strong>
                    <span>核对各工序的指标变化</span>
                    <ArrowUpRight size={15} />
                  </button>
                </div>
                <div className="welcome-foot">
                  <ShieldCheck size={14} />
                  数据不出本机 · 只读分析 · 每一步可追查
                </div>
              </div>
            ) : (
              tasks.map((task) => (
                <div className="conversation-turn" key={task.id} data-task={task.id}>
                  <div className="user-message">
                    <div className="avatar user">
                      <UserRound size={16} />
                    </div>
                    <div>
                      <span className="message-label">
                        你 <small>{dateLabel(task.created_at)}</small>
                      </span>
                      <p>{task.question}</p>
                    </div>
                  </div>
                  <div className="assistant-message" data-answer={task.id}>
                    <div className="avatar bot">
                      <Sparkles size={16} />
                    </div>
                    <div className="assistant-body">
                      <span className="message-label">
                        质析助手{' '}
                        <small>
                          {task.mode === 'offline'
                            ? '内置引擎'
                            : task.model || system?.model}
                        </small>
                      </span>
                      {['queued', 'running'].includes(task.status) ? (
                        <RunningCard
                          message={task.message}
                          events={task.events}
                          evidenceCount={task.evidence?.length || 0}
                          startedAt={task.started_at || task.created_at}
                        />
                      ) : (
                        <EvidenceView
                          task={task}
                          labels={dataset?.mapping}
                          onFollowup={(text) => setQuestion(text)}
                          onError={onError}
                        />
                      )}
                    </div>
                  </div>
                </div>
              ))
            )}
            {busy && !running && (
              <div className="submitting">
                <LoaderCircle size={16} className="spin" />
                正在提交分析…
              </div>
            )}
          </div>
          {moreBelow && (
            <button
              type="button"
              className="scroll-more"
              onClick={() => {
                const box = content.current;
                if (!box) return;
                box.scrollTo({
                  top: box.scrollTop + box.clientHeight * 0.8,
                  behavior: 'smooth',
                });
              }}
            >
              <ChevronDown size={13} />
              下面还有内容
            </button>
          )}
          </div>
          {tasks.some((t) => t.status === 'completed') && abnormal && !busy && (
            <div className="followup-row">
              <span>继续追问</span>
              <button
                onClick={() =>
                  ask(
                    focusValue
                      ? `继续查看 ${focusValue} 相关批次的分布，并给出排查建议。`
                      : '继续按批次下钻，并给出排查建议。',
                  )
                }
              >
                继续下钻 {focusLabel}
                <ArrowUpRight size={12} />
              </button>
              <button
                onClick={() =>
                  ask('请结合已有异常，检索适用的排查文档和建议。')
                }
              >
                查看排查依据
                <ArrowUpRight size={12} />
              </button>
            </div>
          )}
          <form
            className="composer"
            onSubmit={(e) => {
              e.preventDefault();
              ask();
            }}
          >
            <textarea
              aria-label="质量分析问题"
              placeholder={
                sessionId
                  ? `继续追问，例如：继续查看 ${focusLabel} 的批次分布…`
                  : '输入质量问题，例如：最近一周一次通过率为什么下降？'
              }
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              maxLength={2000}
              onKeyDown={(e) => {
                if (
                  e.key === 'Enter' &&
                  !e.shiftKey &&
                  !e.nativeEvent.isComposing
                ) {
                  e.preventDefault();
                  ask();
                }
              }}
            />
            <div className="composer-bottom">
              <label className="mode-selector">
                <Bot size={14} />
                <select
                  aria-label="分析模式"
                  value={mode}
                  onChange={(e) => {
                    setMode(e.target.value);
                    setModeTouched(true);
                  }}
                  disabled={busy}
                >
                  {(catalog?.presets || []).map((p) => (
                    <option value={p.id} key={p.id}>
                      {p.name}
                      {p.tier === 'free'
                        ? ' · 免费 · 免配置'
                        : p.tier === 'free_quota'
                          ? ' · 有免费额度'
                          : p.tier === 'trial'
                            ? ' · 赠送额度'
                            : p.needs_key
                              ? p.has_key
                                ? ' · 已配置'
                                : ' · 待填密钥'
                              : ''}
                    </option>
                  ))}
                  <option value="offline">不调用模型 · 按规则出结论</option>
                </select>
                <ChevronDown size={12} />
              </label>
              <span className="composer-tip">
                Enter 发送 · Shift + Enter 换行
              </span>
              <button
                className="send-button"
                aria-label="发送分析问题"
                disabled={busy || !question.trim() || !dataset || modeBlocked}
                type="submit"
              >
                {busy ? (
                  <LoaderCircle size={17} className="spin" />
                ) : (
                  <ArrowUp size={18} />
                )}
              </button>
            </div>
          </form>
          {modeBlocked && (
            <div className="composer-warning">
              <AlertTriangle size={13} />
              <span>
                {modePreset?.tier === 'free_quota'
                  ? `「${modePreset.name}」有免费额度，去${hostOf(modePreset.signup_url)}注册领取后，把密钥填进来就能用，不用充值。`
                  : modePreset?.tier === 'trial'
                    ? `「${modePreset.name}」需要先填密钥（新用户有赠送额度）。`
                    : `「${modePreset?.name}」需要先填密钥才能分析。`}
              </span>
              {modePreset?.tier === 'free_quota' && modePreset.signup_url && (
                <a
                  className="link-button"
                  href={modePreset.signup_url}
                  target="_blank"
                  rel="noreferrer noopener"
                >
                  去领免费额度
                </a>
              )}
              <button type="button" className="link-button" onClick={openModelSettings}>
                去设置里填
              </button>
            </div>
          )}
        </section>
        <aside className="context-column">
          <section className="context-card">
            <div className="section-line">
              <h3>分析上下文</h3>
              <span className="tag small">
                {sessionId ? '已绑定' : '待开始'}
              </span>
            </div>
            <dl>
              <dt>分析指标</dt>
              <dd>
                一次通过率 <span className="metric-code">FPY</span>
              </dd>
              <dt>当前产品</dt>
              <dd>
                产品 {scope.product_id}{' '}
                <span className="subtle">
                  / {scope.operation_id || '全部工序'}
                </span>
              </dd>
              <dt>分析周期</dt>
              <dd className="date-value">
                <CalendarDays size={13} />
                {scope.start_date}
                <span>至</span>
                {displayEnd(scope.end_date_exclusive)}
              </dd>
              <dt>对比方式</dt>
              <dd>和上一个同样长的周期比</dd>
            </dl>
            <div className="context-note">
              <CircleHelp size={14} />
              <p>“一次通过率”只统计首次检测，复测记录不重复计入。</p>
            </div>
          </section>
          <section className="context-card">
            <div className="section-line">
              <h3>当前数据</h3>
              <Database size={16} className="subtle" />
            </div>
            <div className="dataset-name">
              {dataset?.name || '正在加载数据'}
            </div>
            <span className="simulation-label">
              产线台账 · 第 {dataset?.version || 1} 版
            </span>
            <div className="data-stat-pair">
              <div>
                <strong>{formatNumber(dataset?.event_count || 0)}</strong>
                <span>检测记录</span>
              </div>
              <div>
                <strong>
                  {dataset?.products.length || 0}
                  <small> 种</small>
                </strong>
                <span>覆盖产品</span>
              </div>
            </div>
            <p className="data-coverage">
              数据覆盖 {(dataset?.start_date || '').slice(5)} — {(dataset?.end_date || '').slice(5)}
              <span className="subtle" style={{ marginLeft: 4 }}>{(dataset?.start_date || '').slice(0, 4)} 年</span>
            </p>
            <button className="text-button" onClick={openData}>
              前往数据中心
              <ArrowUpRight size={14} />
            </button>
          </section>
          <section className="guide-card">
            <div className="eyebrow">它是怎么工作的</div>
            <h3>一次有依据的分析</h3>
            {[
              ['01', '理解你的质量问题'],
              ['02', '查询并定位异常分布'],
              ['03', '关联排查文档与建议'],
              ['04', '生成可下载的分析报告'],
            ].map(([n, t]) => (
              <div key={n}>
                <span>{n}</span>
                {t}
              </div>
            ))}
          </section>
        </aside>
      </div>
    </div>
  );
}
