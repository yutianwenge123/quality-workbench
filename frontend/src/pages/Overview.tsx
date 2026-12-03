import { Fragment, useCallback, useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  Activity,
  AlertTriangle,
  ArrowRightLeft,
  ArrowUpRight,
  CheckCircle2,
  ClipboardList,
  Coins,
  Download,
  FileText,
  Gauge,
  PackageOpen,
  Plus,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  TrendingDown,
  TrendingUp,
  Upload,
  Wrench,
  X,
} from 'lucide-react';
import type {
  Brief,
  Changes,
  Copq,
  Dashboard,
  Dataset,
  DimRow,
  ProductInsight,
  Radar,
} from '../types';
import { api, downloadFile, formatNumber, percent } from '../api';

const WINDOWS = [7, 14, 30];

type Props = {
  datasets: Dataset[];
  onError: (message: string) => void;
  refreshDatasets: () => void;
  /** 带着具体问题跳到 AI 工作台 */
  onAskAI: (productId: string, question: string, datasetId: string) => void;
  openImport: () => void;
};

export default function Overview({
  datasets,
  onError,
  refreshDatasets,
  onAskAI,
  openImport,
}: Props) {
  const [datasetId, setDatasetId] = useState('');
  const [days, setDays] = useState(7);
  const [created, setCreated] = useState<Set<string>>(new Set());
  const [product, setProduct] = useState('');
  const [data, setData] = useState<Dashboard | null>(null);
  const [radar, setRadar] = useState<Radar | null>(null);
  const [copq, setCopq] = useState<Copq | null>(null);
  const [changes, setChanges] = useState<Changes | null>(null);
  const [brief, setBrief] = useState<Brief | null>(null);
  const [briefOpen, setBriefOpen] = useState(false);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!datasets.length) {
      setDatasetId('');
      return;
    }
    if (!datasets.some((d) => d.id === datasetId)) setDatasetId(datasets[0].id);
  }, [datasets, datasetId]);

  const load = useCallback(async () => {
    if (!datasetId) return;
    setLoading(true);
    try {
      // 成本与变更点各自失败不该把整页打挂：用 allSettled 兜住
      const [board, alarms, cost, change] = await Promise.all([
        api.dashboard(datasetId, days),
        api.radar(datasetId, Math.min(days, 14)),
        api.copq(datasetId, days).catch(() => null),
        api.changes(datasetId, Math.max(days, 21)).catch(() => null),
      ]);
      setData(board);
      setRadar(alarms);
      setCopq(cost);
      setChanges(change);
      setProduct((current) =>
        board.products.some((p) => p.product_id === current)
          ? current
          : board.products[0]?.product_id || '',
      );
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, [datasetId, days, onError]);

  useEffect(() => {
    void load();
  }, [load]);

  const current: ProductInsight | undefined = useMemo(
    () => data?.products.find((p) => p.product_id === product) || data?.products[0],
    [data, product],
  );

  const downloadReport = async () => {
    if (!datasetId) return;
    try {
      const { markdown } = await api.dailyReport(datasetId);
      const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `质量日报-${data?.window.start_date || ''}.md`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      onError((e as Error).message);
    }
  };

  const openBrief = async () => {
    if (!datasetId) return;
    setBriefOpen(true);
    setBrief(null);
    try {
      setBrief(await api.brief(datasetId, Math.min(days, 14)));
    } catch (e) {
      onError((e as Error).message);
    }
  };

  if (!datasets.length) {
    return (
      <div className="overview">
        <EmptyState openImport={openImport} />
      </div>
    );
  }

  return (
    <div className="overview">
      <header className="ov-head">
        <div>
          <h1>质量驾驶舱</h1>
          <p>
            一屏看清现在的质量水平、谁在拖后腿、从哪天开始不对。每条异常都能点开，
            让 AI 顺着数字查到具体工序和设备。
          </p>
        </div>
        <div className="ov-controls">
          <div className="ov-selects">
            <label>
              <span>用哪份数据</span>
              <select
                value={datasetId}
                onChange={(e) => setDatasetId(e.target.value)}
              >
                {datasets.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name} · 第 {d.version} 版
                  </option>
                ))}
              </select>
            </label>
            <div className="ov-window" role="group" aria-label="统计窗口">
              {WINDOWS.map((value) => (
                <button
                  key={value}
                  className={days === value ? 'active' : ''}
                  onClick={() => setDays(value)}
                >
                  {value} 天
                </button>
              ))}
            </div>
          </div>
          <div className="ov-actions">
            <button onClick={() => void openBrief()} title="一屏看完今天需要在晨会上拍板的事">
              <ClipboardList size={14} />
              晨会简报
            </button>
            <button onClick={() => void load()} disabled={loading}>
              <RefreshCw size={14} className={loading ? 'spin' : ''} />
              刷新
            </button>
            <button onClick={() => void downloadReport()}>
              <FileText size={14} />
              质量日报
            </button>
            <button
              onClick={() => {
                void downloadFile(
                  `/datasets/${datasetId}/export.csv`,
                  `检测台账-${datasetId.slice(0, 6)}.csv`,
                ).catch((e) => onError((e as Error).message));
              }}
            >
              <Download size={14} />
              导出数据
            </button>
            <button className="primary" onClick={openImport}>
              <Upload size={14} />
              接入数据
            </button>
          </div>
        </div>
      </header>

      {data && data.products.length > 1 && (
        <div className="ov-products">
          {data.products.map((item) => (
            <button
              key={item.product_id}
              className={item.product_id === current?.product_id ? 'active' : ''}
              onClick={() => setProduct(item.product_id)}
            >
              {item.label}
              <b>{percent(item.fpy)}</b>
            </button>
          ))}
        </div>
      )}

      {!data || !current ? (
        <div className="ov-loading">
          <RefreshCw size={16} className="spin" />
          正在计算指标…
        </div>
      ) : (
        <>
          {/* 一句话结论：进来先知道「现在最该关心什么」，再往下看细节 */}
          {(() => {
            const delta = current.delta_pp;
            const bad = delta != null && delta < 0 && !!current.significance?.significant;
            const top = current.attribution?.[0];
            const question = bad
              ? `近 ${days} 天 ${current.label} 一次通过率下降 ${Math.abs(delta as number).toFixed(1)} 个百分点，请按工序、设备定位原因。`
              : `近 ${days} 天 ${current.label} 的质量状况如何？主要风险在哪里？`;
            return (
              <div className={`ov-headline ${bad ? 'bad' : 'ok'}`}>
                <span className="ov-headline-icon">
                  {bad ? <AlertTriangle size={16} /> : <CheckCircle2 size={16} />}
                </span>
                <div className="ov-headline-text">
                  <strong>
                    {bad
                      ? `近 ${days} 天${current.label}一次通过率 ${percent(current.fpy)}，比上一周期低 ${Math.abs(delta as number).toFixed(1)} 个百分点`
                      : `近 ${days} 天${current.label}一次通过率 ${percent(current.fpy)}${
                          delta == null
                            ? ''
                            : `，与上一周期相比 ${
                                delta > 0
                                  ? `高 ${delta.toFixed(1)}`
                                  : delta < 0
                                    ? `低 ${Math.abs(delta).toFixed(1)}`
                                    : '持平'
                              } 个百分点`
                        }`}
                  </strong>
                  <small>
                    {bad && top
                      ? `主要拖累：${top.group_value} 工序，把整体一次通过率拉低 ${Math.abs(
                          top.contribution_pp,
                        ).toFixed(1)} 个百分点${
                          top.significant ? '，差距不是抽样波动' : '；但样本偏少，先作参考'
                        } · 共 ${formatNumber(current.inspected)} 件`
                      : `${formatNumber(current.inspected)} 件 · ${current.rty_operations.length} 道工序 · ${
                          current.spc.violations.length
                            ? `控制图有 ${current.spc.violations.length} 个异常点`
                            : '控制图未见异常'
                        }`}
                  </small>
                </div>
                <button onClick={() => onAskAI(current.product_id, question, datasetId)}>
                  让 AI 查到底
                  <ArrowUpRight size={13} />
                </button>
              </div>
            );
          })()}

          <section className="kpi-grid">
            <Kpi
              icon={<Gauge size={16} />}
              label="一次通过率"
              title="首次检测就合格的件数占比。返修后才合格的不算进来，所以它最能反映真实制造水平。"
              value={percent(current.fpy)}
              delta={current.delta_pp}
              hint={`首检合格 ${formatNumber(current.passed)}/${formatNumber(current.inspected)} 件`}
              tone="accent"
            />
            <Kpi
              icon={<Activity size={16} />}
              label="直通率 RTY"
              title="一件产品从第一道工序走到最后、全程不返工的估计概率。由各工序合格率连乘得出。"
              value={percent(current.rty)}
              hint={`${current.rty_operations.length} 道工序连乘（估算）`}
              tone="info"
            />
            <Kpi
              icon={<ArrowRightLeft size={16} />}
              label="首轮直通率"
              title="同一件产品在每道工序都一次合格的比例。比上面的估算更严格，按件逐一核对。"
              value={percent(current.rty_unit)}
              hint={`${formatNumber(current.first_pass_units)}/${formatNumber(
                current.multi_operation_units,
              )} 件一次做对 · 返修救回 ${formatNumber(current.recovered_units)} 件`}
              tone="accent"
            />
            <Kpi
              icon={<TrendingDown size={16} />}
              label="不合格品"
              title="首次检测判定不合格的件数，也就是这一期要处理的不良。"
              value={formatNumber(current.inspected - current.passed)}
              hint={`不良率 ${percent(current.fail_rate)}`}
              tone="danger"
            />
            <Kpi
              icon={<RefreshCw size={16} />}
              label="复测占比"
              title="返修后重新送检的比例。占比高，通常意味着返工量大，或判定标准来回变。"
              value={percent(current.retest_rate)}
              hint={`${formatNumber(current.retest_count)} 条复测，不重复计入首检`}
              tone="warn"
            />
            <Kpi
              icon={<ShieldAlert size={16} />}
              label="待查异常"
              title="系统自动扫出来、值得人看一眼的异常数量，等同于右侧「质量雷达」里的条目。"
              value={radar ? `${radar.counts.high + radar.counts.medium} 项` : '—'}
              hint={radar ? `需马上处理 ${radar.counts.high} · 建议跟进 ${radar.counts.medium}` : '正在扫描'}
              tone={radar && radar.counts.high ? 'danger' : 'accent'}
            />
          </section>

          <div className="ov-grid">
            <section className="ov-panel span-2">
              <header>
                <h2>
                  <Activity size={15} /> 每天的不合格率与正常波动范围
                </h2>
                <span className="ov-hint">
                  平时水平 {(current.spc.center == null ? '—' : (current.spc.center * 100).toFixed(2) + '%')}
                  {current.spc.violations.length
                    ? ` · ${current.spc.violations.length} 个异常点`
                    : ' · 一切正常'}
                </span>
              </header>
              <SpcChart insights={current} />
            </section>

            <section className="ov-panel">
              <header>
                <h2>
                  <ShieldAlert size={15} /> 质量雷达
                </h2>
                <span className="ov-hint">{radar?.summary || '扫描中'}</span>
              </header>
              <RadarList
                radar={radar}
                onAsk={(question) => onAskAI(current.product_id, question, datasetId)}
                onCreate={async (signature) => {
                  try {
                    await api.createAction(datasetId, { signature });
                    setCreated((prev) => new Set(prev).add(signature));
                  } catch (error) {
                    onError((error as Error).message);
                  }
                }}
                created={created}
              />
            </section>

            <section className="ov-panel">
              <header>
                <h2>
                  <PackageOpen size={15} /> 缺陷帕累托
                </h2>
                <span className="ov-hint">前三类占 {percent(current.defects.length ? current.defects.slice(0, 3).reduce((sum, d) => sum + d.share, 0) : null)}</span>
              </header>
              <ParetoChart defects={current.defects} />
            </section>

            <section className="ov-panel span-2">
              <header>
                <h2>
                  <TrendingUp size={15} /> 维度对比
                </h2>
                <span className="ov-hint">本期 vs 前一等长周期 · 按影响排序</span>
              </header>
              {current.attribution && current.attribution.length > 0 && (
                <div className="ov-attrib">
                  <strong>谁把整体拉下来了</strong>
                  {current.attribution.map((item) => (
                    <span key={item.group_value}>
                      {item.group_value}
                      <em>{Math.abs(item.contribution_pp).toFixed(2)} 个百分点</em>
                      {!item.significant && <small>样本偏少</small>}
                    </span>
                  ))}
                  <p>
                    不只看谁降得最狠，还算上它在总量里的份量——这样排出来的才是真正影响整体的人。
                  </p>
                </div>
              )}
              <DimCompare
                title="工序"
                rows={current.operations}
                baseline={current.fpy}
                onAsk={(value) =>
                  onAskAI(current.product_id, `${value} 工序一次通过率为什么变化？请定位到设备。`, datasetId)
                }
              />
              <DimCompare
                title="设备"
                rows={current.equipment.slice(0, 6)}
                baseline={current.fpy}
                onAsk={(value) =>
                  onAskAI(current.product_id, `${value} 设备一次通过率偏低，请按批次排查原因。`, datasetId)
                }
              />
              {current.shifts.length > 0 && (
                <DimCompare title="班次" rows={current.shifts} baseline={current.fpy} />
              )}
              <p className="dim-legend">
                <i className="dim-legend-line" />
                竖线是整体一次通过率 {percent(current.fpy)}
                {current.previous_fpy != null && `（上一周期 ${percent(current.previous_fpy)}）`}
                ，条比竖线短就是在拖后腿。
              </p>
            </section>

            <section className="ov-panel">
              <header>
                <h2>
                  <ArrowRightLeft size={15} /> 逃逸与漏判
                </h2>
                <span className="ov-hint">前后工序互相对账</span>
              </header>
              <EscapePanel escape={current.escape} />
            </section>

            <section className="ov-panel">
              <header>
                <h2>
                  <Wrench size={15} /> 变更前后对比
                </h2>
                <span className="ov-hint">维修、校准、换型前后各看一周</span>
              </header>
              <ChangePanel changes={changes} />
            </section>

            <section className="ov-panel">
              <header>
                <h2>
                  <Coins size={15} /> 质量损失（估算）
                </h2>
                <span className="ov-hint">
                  {copq?.configured ? `按${copq.currency === 'CNY' ? '人民币' : copq.currency}估算` : '填一次单件成本就能算'}
                </span>
              </header>
              <CopqPanel
                copq={copq}
                onSave={async (unitCost, reworkCost) => {
                  try {
                    await api.updateDatasetConfig(datasetId, {
                      cost: { unit_cost: unitCost, rework_cost: reworkCost },
                    });
                    await load();
                  } catch (error) {
                    onError((error as Error).message);
                  }
                }}
              />
            </section>
          </div>

          <details className="ov-method">
            <summary>这些数字是怎么算出来的</summary>
            <ul>
              <li>
                <b>一次通过率</b>只算第一次检测：返修后再检合格的，不算进分子，也不重复算进分母。
              </li>
              <li>
                <b>直通率</b>给两个口径：一个用各工序合格率连乘，快、适合看趋势；
                一个逐件核对「每道工序都一次合格」，严、适合对外汇报。两个数不一样是正常的。
              </li>
              <li>
                <b>控制图</b>按每天的不合格率画，中间线是平时水平，虚线是正常波动范围。
                当天检测少于 10 件的日期不参与判断，避免「3 件坏 1 件」这种假警报。
              </li>
              <li>
                <b>质量雷达</b>一次会扫几十项，查得越多越容易碰巧看到下降，
                所以系统统一复查了一遍，只留下复查后仍然成立的异常。
              </li>
              <li>当前查看的是产线检测台账，统计口径与质检报表一致。</li>
            </ul>
          </details>

          {briefOpen && (
            <BriefDrawer brief={brief} days={days} onClose={() => setBriefOpen(false)} />
          )}
        </>
      )}
    </div>
  );
}

function EmptyState({ openImport }: { openImport: () => void }) {
  return (
    <div className="ov-empty">
      <div className="ov-empty-icon">
        <PackageOpen size={26} />
      </div>
      <h2>还没有可分析的质量数据</h2>
        <p>
          把车间的检测台账（CSV / Excel）导进来，系统会自动认列、校验并生成快照；
          导入成功的台账会一直留在你这个账号里，下次登录直接接着分析。
        </p>
      <button className="primary" onClick={openImport}>
        <Upload size={15} /> 去接入数据
      </button>
    </div>
  );
}

const money = (value: number | null | undefined, currency = 'CNY') => {
  if (value == null) return '—';
  const sign = currency === 'CNY' ? '¥' : `${currency} `;
  return `${sign}${formatNumber(Math.round(value))}`;
};

function EscapePanel({ escape }: { escape: ProductInsight['escape'] }) {
  if (!escape || !escape.pairs.length) {
    return (
      <div className="panel-empty">
        需要同一单件在至少两道相邻工序都有首检记录，才能对账逃逸与漏判。
      </div>
    );
  }
  const maxRate = Math.max(
    0.01,
    ...escape.pairs.flatMap((pair) => [pair.escaped_rate ?? 0, pair.missed_rate ?? 0]),
  );
  return (
    <div className="esc">
      {escape.pairs.map((pair) => (
        <div className="esc-pair" key={`${pair.from}-${pair.to}`}>
          <div className="esc-head">
            <span>
              {pair.from} <ArrowRightLeft size={11} /> {pair.to}
            </span>
            <em>流转 {formatNumber(pair.throughput)} 件</em>
          </div>
          {[
            { label: '逃逸', count: pair.escaped, rate: pair.escaped_rate, tone: 'danger' },
            { label: '漏判', count: pair.missed, rate: pair.missed_rate, tone: 'warn' },
          ].map((row) => (
            <div className="esc-row" key={row.label}>
              <i>{row.label}</i>
              <span className="esc-track">
                <b
                  className={`esc-${row.tone}`}
                  style={{ width: `${Math.max(2, ((row.rate ?? 0) / maxRate) * 100)}%` }}
                />
              </span>
              <em>
                {formatNumber(row.count)} 件 · {percent(row.rate)}
              </em>
            </div>
          ))}
        </div>
      ))}
      <div className="esc-total">
        <span>
          合计逃逸 <b>{formatNumber(escape.total_escaped)}</b> 件
        </span>
        <span>
          合计漏判 <b>{formatNumber(escape.total_missed)}</b> 件
        </span>
      </div>
      {escape.detected.length > 0 &&
        (() => {
          const total = escape.detected.reduce((sum, item) => sum + item.failures, 0) || 1;
          return (
            <div className="esc-detected">
              <strong>各工序检出不良</strong>
              {escape.detected.map((item) => (
                <div className="esc-row" key={item.operation_id}>
                  <i>{item.operation_id}</i>
                  <span className="esc-track">
                    <b
                      className="esc-info"
                      style={{ width: `${Math.max(2, (item.failures / total) * 100)}%` }}
                    />
                  </span>
                  <em>{formatNumber(item.failures)} 条</em>
                </div>
              ))}
            </div>
          );
        })()}
      <p className="esc-note">
        逃逸＝前道放行、后道判不合格，说明前道检验有漏检风险；漏判＝前道判不合格、后道判合格，
        多为误判或返修后复检放行。
      </p>
    </div>
  );
}

function ChangePanel({ changes }: { changes: Changes | null }) {
  if (!changes) return <div className="panel-empty">正在对齐变更点…</div>;
  const points = changes.changepoints || [];
  const events = changes.events || [];
  if (!points.length && !events.length) {
    return <div className="panel-empty">近期没有明显拐点，也没有登记维保 / 换型事件。</div>;
  }
  const deltaClass = (value: number | null | undefined) =>
    value != null && value < 0 ? 'down' : 'up';
  return (
    <div className="chg">
      {points.length > 0 && (
        <>
          <strong className="chg-caption">良率哪天开始变的 · 前后各看 {changes.window_days} 天</strong>
          <ul className="chg-list">
            {points.slice(0, 3).map((point) => (
              <li key={`${point.product}-${point.date}`}>
                <span className="chg-date">{point.date.slice(5)}</span>
                <span className="chg-main">
                  <b>
                    {percent(point.before_yield)} → {percent(point.after_yield)}
                  </b>
                  <small>
                    产品 {point.product} · 前后差异明确，值得去查
                  </small>
                </span>
                <em className={deltaClass(point.delta_pp)}>
                  {point.delta_pp == null
                    ? '—'
                    : `${point.delta_pp > 0 ? '+' : ''}${point.delta_pp.toFixed(1)} 个点`}
                </em>
              </li>
            ))}
          </ul>
        </>
      )}
      <strong className="chg-caption">登记的变更事件</strong>
      {events.length ? (
        <ul className="chg-list">
          {events.slice(0, 3).map((event) => (
            <li key={event.id}>
              <span className="chg-date">{event.event_date.slice(5)}</span>
              <span className="chg-main">
                <b>
                  {event.kind} · {event.equipment_id}
                </b>
                <small>{event.verdict_label || '—'}</small>
              </span>
              <em className={deltaClass(event.delta_pp)}>
                {event.delta_pp == null
                  ? '—'
                  : `${event.delta_pp > 0 ? '+' : ''}${event.delta_pp.toFixed(1)} 个点`}
              </em>
            </li>
          ))}
        </ul>
      ) : (
        <p className="chg-hint">
          还没有登记维保或换型事件。到「行动中心」记一次校准 / 换型，系统会自动比对前后良率。
        </p>
      )}
      <p className="chg-note">{changes.note}</p>
    </div>
  );
}

function CopqPanel({
  copq,
  onSave,
}: {
  copq: Copq | null;
  onSave: (unitCost: number, reworkCost: number) => Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const [unit, setUnit] = useState('');
  const [rework, setRework] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (copq && !copq.configured) setEditing(true);
  }, [copq?.configured]);

  if (!copq) return <div className="panel-empty">正在估算质量成本…</div>;

  if (editing) {
    return (
      <div className="copq-form">
        <p>
          填一个单件成本，就能把「良率掉了几个点」折算成钱：报废损失 + 返工成本。
          只做估算，不改动任何原始数据。
        </p>
        <label>
          <span>单件成本（元）</span>
          <input
            type="number"
            min={0}
            step={1}
            value={unit}
            placeholder="例如 120"
            onChange={(e) => setUnit(e.target.value)}
          />
        </label>
        <label>
          <span>单件返工成本（元）</span>
          <input
            type="number"
            min={0}
            step={1}
            value={rework}
            placeholder="留空按单件成本 30% 计"
            onChange={(e) => setRework(e.target.value)}
          />
        </label>
        <div className="copq-form-actions">
          {copq.configured && (
            <button onClick={() => setEditing(false)} disabled={saving}>
              取消
            </button>
          )}
          <button
            className="primary"
            disabled={saving || !unit}
            onClick={async () => {
              setSaving(true);
              try {
                await onSave(Number(unit), Number(rework || 0));
                setEditing(false);
              } finally {
                setSaving(false);
              }
            }}
          >
            {saving ? '保存中…' : '保存并估算'}
          </button>
        </div>
      </div>
    );
  }

  const items = copq.items.filter((item) => item.total != null);
  const max = Math.max(1, ...items.map((item) => item.total ?? 0));
  return (
    <div className="copq">
      <div className="copq-total">
        <div>
          <span>这一期的报废与返工损失</span>
          <strong>{money(copq.total, copq.currency)}</strong>
        </div>
        <div>
          <span>比上一周期多花的</span>
          <strong className={(copq.excess_total ?? 0) > 0 ? 'down' : 'up'}>
            {money(copq.excess_total, copq.currency)}
          </strong>
        </div>
      </div>
      {items.map((item) => (
        <div className="copq-row" key={item.product_id}>
          <i>{item.label}</i>
          <span className="copq-track">
            <b style={{ width: `${Math.max(2, ((item.total ?? 0) / max) * 100)}%` }} />
          </span>
          <em>{money(item.total, copq.currency)}</em>
          <small>
            报废 {item.failed_units} 件 · 返工 {item.retests} 次
          </small>
        </div>
      ))}
      <div className="copq-foot">
        <p>{copq.note}</p>
        <button onClick={() => setEditing(true)}>改成本</button>
      </div>
    </div>
  );
}

function BriefDrawer({
  brief,
  days,
  onClose,
}: {
  brief: Brief | null;
  days: number;
  onClose: () => void;
}) {
  return createPortal(
    <div className="drawer-mask" onClick={onClose} role="presentation">
      <aside className="drawer" onClick={(event) => event.stopPropagation()}>
        <header>
          <div>
            <h2>晨会简报</h2>
            <small>{brief ? `${brief.day} · 近 ${days} 天` : '正在生成…'}</small>
          </div>
          <button onClick={onClose} aria-label="关闭">
            <X size={16} />
          </button>
        </header>
        {!brief ? (
          <div className="panel-empty">正在生成…</div>
        ) : (
          <div className="drawer-body">
            <p className="drawer-summary">{brief.signals.summary}</p>

            {brief.cards.map((card) => (
              <section className="brief-card" key={card.product_id}>
                <div className="brief-card-head">
                  <strong>{card.label}</strong>
                  <span>
                    一次通过率 {percent(card.fpy)} · 不合格 {formatNumber(card.failed)} 件
                  </span>
                </div>
                {card.target != null && (
                  <p className={card.gap_pp != null && card.gap_pp < 0 ? 'down' : 'up'}>
                    目标 {percent(card.target)}，{card.gap_pp != null && card.gap_pp < 0 ? '还差' : '高出'}{' '}
                    {card.gap_pp == null ? '—' : Math.abs(card.gap_pp).toFixed(1)} 个百分点
                  </p>
                )}
                {card.top_drags.length > 0 && (
                  <ul>
                    {card.top_drags.map((drag) => (
                      <li key={drag.group_value}>
                        主要拖累：{drag.group_value} 工序，拉低{' '}
                        {Math.abs(drag.contribution_pp).toFixed(1)} 个百分点
                        {drag.significant ? '' : '（样本偏少，先作参考）'}
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            ))}

            <section className="brief-block">
              <h3>今天要拍板的事</h3>
              {brief.top_signals.length ? (
                <ul>
                  {brief.top_signals.map((signal) => (
                    <li key={signal.id}>
                      <b>【{signal.severity === 'high' ? '高' : signal.severity === 'medium' ? '中' : '低'}】</b>{' '}
                      {signal.title}
                      <small>{signal.action}</small>
                    </li>
                  ))}
                </ul>
              ) : (
                <p>雷达没有高优先信号。</p>
              )}
            </section>

            <section className="brief-block">
              <h3>
                行动项 {brief.actions.open} 项未关闭
                {brief.actions.overdue ? `，其中 ${brief.actions.overdue} 项已超期` : ''}
              </h3>
              {brief.actions.items.length ? (
                <ul>
                  {brief.actions.items.slice(0, 5).map((item) => (
                    <li key={item.id}>
                      {item.title}
                      <small>
                        {item.owner || '未指派'} · 截止 {item.due_date}
                        {item.overdue ? ' · 已超期' : ''}
                      </small>
                    </li>
                  ))}
                </ul>
              ) : (
                <p>目前没有未关闭的行动项。</p>
              )}
            </section>

            {brief.estimated_loss != null && (
              <p className="drawer-loss">
                按当前缺陷结构估算，本期损失约 <b>{money(brief.estimated_loss)}</b>。
              </p>
            )}
            <p className="drawer-note">{brief.note}</p>
          </div>
        )}
      </aside>
    </div>,
    document.body,
  );
}

function Kpi({
  icon,
  label,
  title,
  value,
  hint,
  delta,
  tone,
}: {
  icon: React.ReactNode;
  label: string;
  /** 指标解释：用户看名字不懂时，悬停能问清楚，不靠猜 */
  title?: string;
  value: string;
  hint: string;
  delta?: number | null;
  tone: 'accent' | 'info' | 'danger' | 'warn';
}) {
  return (
    <div className={`kpi tone-${tone}`} title={title}>
      <div className="kpi-label">
        {icon}
        {label}
      </div>
      <div className="kpi-main">
        <strong>{value}</strong>
        {delta != null && (
          <em className={delta < 0 ? 'down' : 'up'}>
            {delta > 0 ? '↑' : delta < 0 ? '↓' : '·'} {Math.abs(delta).toFixed(1)}
            <i>个百分点</i>
          </em>
        )}
      </div>
      <div className="kpi-foot">
        <span>{hint}</span>
      </div>
    </div>
  );
}

function SpcChart({ insights }: { insights: ProductInsight }) {
  const points = insights.spc.points;
  if (!points.length) return <div className="chart-empty">此窗口没有首检数据</div>;
  const width = 720;
  const height = 240;
  const left = 46;
  const right = 16;
  const top = 16;
  const bottom = 34;
  const values = points.flatMap((p) => [p.p ?? 0, p.ucl ?? 0, p.lcl ?? 0]);
  const max = Math.max(0.05, ...values) * 1.12;
  const x = (i: number) =>
    left + (width - left - right) * (points.length === 1 ? 0.5 : i / (points.length - 1));
  const y = (value: number) => top + (height - top - bottom) * (1 - value / max);
  const line = (key: 'p' | 'ucl' | 'lcl') =>
    points
      .map((p, i) => (p[key] == null ? null : `${x(i)},${y(p[key] as number)}`))
      .filter(Boolean)
      .join(' ');
  const flagged = new Set(insights.spc.violations.map((v) => v.date));
  return (
    <div className="spc">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="不合格品率控制图">
        {[0, 0.25, 0.5, 0.75, 1].map((ratio) => (
          <g key={ratio}>
            <line
              x1={left}
              y1={y(max * ratio)}
              x2={width - right}
              y2={y(max * ratio)}
              stroke="var(--line-2)"
              strokeDasharray="3 5"
            />
            <text x={left - 8} y={y(max * ratio) + 4} textAnchor="end">
              {(max * ratio * 100).toFixed(1)}%
            </text>
          </g>
        ))}
        <polyline points={line('ucl')} fill="none" stroke="var(--warn)" strokeWidth="1.4" strokeDasharray="6 4" />
        <polyline points={line('lcl')} fill="none" stroke="var(--warn)" strokeWidth="1.4" strokeDasharray="6 4" />
        {insights.spc.center != null && (
          <line
            x1={left}
            y1={y(insights.spc.center)}
            x2={width - right}
            y2={y(insights.spc.center)}
            stroke="var(--info)"
            strokeWidth="1.4"
          />
        )}
        <polyline points={line('p')} fill="none" stroke="var(--chart-1)" strokeWidth="2.4" strokeLinejoin="round" />
        {points.map((point, i) =>
          point.p == null ? null : (
            <circle
              key={point.event_date}
              cx={x(i)}
              cy={y(point.p)}
              r={flagged.has(point.event_date) ? 5 : 3.6}
              fill={flagged.has(point.event_date) ? 'var(--danger)' : 'var(--surface-solid)'}
              stroke={flagged.has(point.event_date) ? 'var(--danger)' : 'var(--chart-1)'}
              strokeWidth="2"
            >
              <title>
                {point.event_date}：不合格率 {(point.p * 100).toFixed(2)}%，样本 {point.inspected}
                {flagged.has(point.event_date) ? '（判异）' : ''}
              </title>
            </circle>
          ),
        )}
        {points
          .filter((_, i) => points.length <= 10 || i % Math.ceil(points.length / 10) === 0)
          .map((point) => (
            <text
              key={point.event_date}
              x={x(points.indexOf(point))}
              y={height - 10}
              textAnchor="middle"
            >
              {point.event_date.slice(5)}
            </text>
          ))}
      </svg>
      <div className="spc-legend">
        <span>
          <i className="dot p" /> 每天的不合格率
        </span>
        <span>
          <i className="dot cl" /> 平时水平
        </span>
        <span>
          <i className="dot lim" /> 正常波动范围
        </span>
        <span className="spc-note">{insights.spc.note}</span>
      </div>
    </div>
  );
}

function RadarList({
  radar,
  onAsk,
  onCreate,
  created,
}: {
  radar: Radar | null;
  onAsk: (question: string) => void;
  onCreate: (signature: string) => Promise<void>;
  created: Set<string>;
}) {
  const [sortByLoss, setSortByLoss] = useState(false);
  const hasLoss = Boolean(radar?.findings.some((item) => item.loss != null));
  const findings = useMemo(() => {
    const list = [...(radar?.findings || [])];
    if (sortByLoss) list.sort((a, b) => (b.loss ?? 0) - (a.loss ?? 0));
    return list.slice(0, 6);
  }, [radar, sortByLoss]);

  if (!radar) return <div className="chart-empty">正在扫描…</div>;
  if (!radar.findings.length)
    return (
      <div className="radar-clear">
        <CheckCircle2 size={18} />
        <div>
          <strong>近期没有需要立即处理的异常</strong>
          <p>{radar.summary}</p>
        </div>
      </div>
    );
  return (
    <div className="radar-wrap">
      <div className="radar-tools">
        <span title={radar.fdr?.note || ''}>
          {radar.fdr ? `已排除巧合 · 本轮查了 ${radar.fdr.tested} 项` : '本轮未做复查'}
        </span>
        {hasLoss && (
          <button className={sortByLoss ? 'active' : ''} onClick={() => setSortByLoss((v) => !v)}>
            按损失排序 · {money(radar.estimated_loss, radar.currency)}
          </button>
        )}
      </div>
      <ul className="radar-list">
        {findings.map((item) => (
          <li key={item.id} className={`sev-${item.severity}`}>
            <div className="radar-dot" />
            <div className="radar-body">
              <strong>{item.title}</strong>
              {item.loss != null && (
                <span className="radar-loss">
                  估算损失 ≈{money(item.loss, radar.currency)}
                </span>
              )}
              <p>{item.detail}</p>
              <small>{item.action}</small>
            </div>
            <div className="radar-acts">
              {item.question && (
                <button className="radar-ask" onClick={() => onAsk(item.question as string)}>
                  <Sparkles size={13} /> AI 深挖
                </button>
              )}
              <button
                className="radar-make"
                disabled={created.has(item.id)}
                onClick={() => onCreate(item.id)}
              >
                {created.has(item.id) ? <CheckCircle2 size={13} /> : <Plus size={13} />}
                {created.has(item.id) ? '已建单' : '建单'}
              </button>
            </div>
          </li>
        ))}
      </ul>
      <p className="radar-foot">{radar.note}</p>
    </div>
  );
}

function ParetoChart({ defects }: { defects: ProductInsight['defects'] }) {
  if (!defects.length) return <div className="chart-empty">该窗口没有不合格记录</div>;
  const max = Math.max(...defects.map((d) => d.failures));
  return (
    <div className="pareto">
      {defects.map((item) => (
        <div className="pareto-row" key={item.defect}>
          <span className="pareto-name" title={item.defect}>
            {item.defect}
          </span>
          <div className="pareto-track">
            <span style={{ width: `${(item.failures / max) * 100}%` }} />
          </div>
          <b>{item.failures}</b>
          <em>{percent(item.share)}</em>
          <small>{percent(item.cumulative_share)}</small>
        </div>
      ))}
      <div className="pareto-legend">
        <span>数量</span>
        <span>占比</span>
        <span>累计</span>
      </div>
    </div>
  );
}

function DimCompare({
  title,
  rows,
  baseline,
  onAsk,
}: {
  title: string;
  rows: DimRow[];
  /** 产品整体良率：条上画一条参考线，一眼看出谁在平均线以下 */
  baseline?: number | null;
  onAsk?: (value: string) => void;
}) {
  const [onlySig, setOnlySig] = useState(false);
  const [open, setOpen] = useState('');

  if (!rows.length) return null;

  // 「只看显著」只应筛掉「检验过但没差异」的项；样本不足的行仍保留，
  // 否则用户会以为这个维度干净了，其实是数据不够判断。
  const shown = onlySig
    ? rows.filter((row) => row.significant || row.comparable === false)
    : rows;
  const sigCount = rows.filter((row) => row.significant).length;

  return (
    <div className="dim-block">
      <div className="dim-head">
        <div className="dim-title">{title}</div>
        {sigCount > 0 && (
          <button
            className={`dim-filter ${onlySig ? 'on' : ''}`}
            onClick={() => setOnlySig((v) => !v)}
            title={onlySig ? '显示全部' : `只看确实有差异的 ${sigCount} 项`}
          >
            {onlySig ? `显示全部 · ${rows.length}` : `只看有差异的 · ${sigCount}`}
          </button>
        )}
      </div>
      {shown.length === 0 && (
        <div className="dim-title" style={{ padding: '2px 0' }}>
          这个维度上，各组的差别都还在正常波动内
        </div>
      )}
      {shown.map((row) => {
        const low = (row.yield ?? 0) < 0.9;
        const sigLabel = row.significant
          ? '有差异'
          : row.comparable === false
            ? '样本少'
            : row.p_value != null
              ? '没差别'
              : '—';
        const expandable = row.p_value != null || row.ci_low != null || row.sample_note;
        const isOpen = open === row.group_value;
        return (
          <Fragment key={row.group_value}>
            <div className="dim-row">
              <span className="dim-name" title={row.group_value}>
                {row.group_value}
              </span>
              <div className="dim-track">
                <span
                  className={low ? 'low' : ''}
                  style={{ width: `${(row.yield ?? 0) * 100}%` }}
                />
                {baseline != null && baseline > 0 && baseline < 1 && (
                  <i
                    className="dim-base"
                    style={{ left: `${baseline * 100}%` }}
                    title={`产品整体 ${percent(baseline)}`}
                  />
                )}
              </div>
              <b>{percent(row.yield)}</b>
              <em className={(row.delta_pp ?? 0) < 0 ? 'down' : 'up'}>
                {row.delta_pp == null ? '—' : `${row.delta_pp > 0 ? '+' : ''}${row.delta_pp.toFixed(1)}`}
              </em>
              <span
                className={`dim-sig ${row.significant ? 'on' : row.comparable === false ? 'weak' : ''} ${expandable ? '' : 'empty'}`}
                title={
                  expandable
                    ? '点开看具体数字'
                    : row.sample_note ||
                      (row.p_value != null ? '目前看不出真实差别，这次高低可能只是波动' : '样本太少，先不下结论')
                }
                onClick={() => expandable && setOpen(isOpen ? '' : row.group_value)}
              >
                {sigLabel}
              </span>
              {row.contribution_pp != null && row.contribution_pp < 0 && (
                <span className="dim-contrib" title="把整体一次通过率拉低了多少（已按占比折算）">
                  {row.contribution_pp.toFixed(1)}
                </span>
              )}
              {onAsk && (
                <button
                  className="dim-ask"
                  title="让 AI 分析这个维度"
                  onClick={() => onAsk(row.group_value)}
                >
                  <ArrowUpRight size={12} />
                </button>
              )}
            </div>
            {isOpen && (
              <div className="dim-detail">
                <span>
                  本期 <b>{percent(row.yield)}</b>（{formatNumber(row.passed)}/
                  {formatNumber(row.inspected)}）
                </span>
                <span>
                  上期 <b>{row.previous_yield == null ? '—' : percent(row.previous_yield)}</b>
                  {row.previous_inspected > 0 && `（${formatNumber(row.previous_inspected)} 件）`}
                </span>
                {row.delta_pp != null && (
                  <span>
                    和上一周期比{' '}
                    <b>
                      {row.delta_pp > 0 ? '+' : ''}
                      {row.delta_pp.toFixed(2)} 个百分点
                    </b>
                  </span>
                )}
                {row.p_value != null && (
                  <span>
                    统计检验{' '}
                    <b>{row.p_value < 0.0001 ? 'p<0.0001' : `p=${row.p_value.toFixed(3)}`}</b>
                    <em className="dim-detail-note">越小越说明不是巧合</em>
                  </span>
                )}
                {row.ci_low != null && row.ci_high != null && (
                  // 后端 wilson_interval 给的是良率区间（0–1 的比例），不是百分点差
                  <span>
                    95% 可信范围{' '}
                    <b>
                      {percent(row.ci_low)} ~ {percent(row.ci_high)}
                    </b>
                  </span>
                )}
                {row.contribution_pp != null && (
                  <span>
                    整体影响 <b>{row.contribution_pp > 0 ? '+' : ''}{row.contribution_pp.toFixed(2)} 个百分点</b>
                  </span>
                )}
                {row.sample_note && <span>{row.sample_note}</span>}
              </div>
            )}
          </Fragment>
        );
      })}
    </div>
  );
}

export function SeverityBadge({ level }: { level: string }) {
  return (
    <span className={`sev-badge ${level}`}>
      {level === 'high' ? <AlertTriangle size={11} /> : null}
      {level === 'high' ? '高' : level === 'medium' ? '中' : '低'}
    </span>
  );
}
