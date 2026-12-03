import { useEffect, useState } from 'react';
import {
  Database,
  Download,
  RefreshCw,
  ArrowUpRight,
  CheckCircle2,
  Rows3,
  Boxes,
  CalendarDays,
  Code2,
  ChevronLeft,
  ChevronRight,
  Plug,
  FileSpreadsheet,
  LoaderCircle,
} from 'lucide-react';
import { api, formatNumber, dateLabel, percent } from '../api';
import type {
  Dataset,
  Preview,
  Scope,
  Source,
  TrendPoint,
  Evidence,
  DataHealth,
} from '../types';
import { ComparisonBars, TrendChart } from '../components/Charts';
import DataHealthPanel from '../components/DataHealthPanel';

export default function DataCenter({
  datasets,
  onRefresh,
  onError,
  startAnalysis,
}: {
  datasets: Dataset[];
  onRefresh: () => void;
  onError: (message: string) => void;
  startAnalysis: (datasetId?: string) => void;
}) {
  const [datasetId, setDatasetId] = useState(datasets[0]?.id || '');
  const [tab, setTab] = useState('overview');
  const [page, setPage] = useState(1);
  const [product, setProduct] = useState('');
  const [operation, setOperation] = useState('');
  const [preview, setPreview] = useState<Preview | null>(null);
  const [sources, setSources] = useState<Source[]>([]);
  const [chartProduct, setChartProduct] = useState('A');
  const [metrics, setMetrics] = useState<Evidence | null>(null);
  const [trend, setTrend] = useState<TrendPoint[]>([]);
  const [syncing, setSyncing] = useState(false);
  const [notice, setNotice] = useState('');
  const [health, setHealth] = useState<DataHealth | null>(null);
  const [healthLoading, setHealthLoading] = useState(false);
  const [healthTick, setHealthTick] = useState(0);
  const dataset = datasets.find((d) => d.id === datasetId) || datasets[0];
  useEffect(() => {
    if (!dataset?.id) return;
    let active = true;
    setHealthLoading(true);
    api
      .datasetHealth(dataset.id)
      .then((h) => {
        if (active) setHealth(h);
      })
      .catch((e) => onError(e.message))
      .finally(() => {
        if (active) setHealthLoading(false);
      });
    return () => {
      active = false;
    };
  }, [dataset?.id, healthTick, onError]);
  useEffect(() => {
    api
      .sources()
      .then(setSources)
      .catch((e) => onError(e.message));
  }, [onError]);
  useEffect(() => {
    if (!dataset) return;
    let active = true;
    setPreview(null);
    api
      .preview(dataset.id, page, product, operation)
      .then((p) => {
        if (active) setPreview(p);
      })
      .catch((e) => onError(e.message));
    return () => {
      active = false;
    };
  }, [dataset?.id, page, product, operation, onError]);
  useEffect(() => {
    if (!dataset) return;
    let active = true;
    const product = dataset.products.includes(chartProduct)
      ? chartProduct
      : dataset.products[0];
    if (product !== chartProduct) setChartProduct(product);
    const scope: Scope = {
      product_id: product,
      start_date: dataset.suggested_start,
      end_date_exclusive: dataset.suggested_end_exclusive,
    };
    api
      .metrics(dataset.id, scope)
      .then((data) => {
        if (active) {
          setMetrics(data.metrics);
          setTrend(data.trend);
        }
      })
      .catch((e) => onError(e.message));
    return () => {
      active = false;
    };
  }, [dataset?.id, chartProduct, onError]);
  return (
    <div className="data-page">
      <div className="page-title-row">
        <div>
          <div className="eyebrow">数据可信度</div>
          <h1>
            数据中心<span className="tag">可信分析的起点</span>
          </h1>
          <p>先确认数据干不干净，后面的结论才站得住。这里能看覆盖范围、逐条核对检测记录。</p>
        </div>
        <div className="button-group">
          <a className="secondary" href="/api/data/template.csv">
            <Download size={15} />
            下载模板
          </a>
          <a className="primary" href="/api/data/template.csv">
            <Download size={15} />
            下载导入模板
          </a>
        </div>
      </div>
      {notice && (
        <div className="notice">
          <CheckCircle2 size={16} />
          {notice}
          <button onClick={() => setNotice('')}>关闭</button>
        </div>
      )}
      <div className="stats-grid">
        {[
          {
            icon: Database,
            label: '检测记录',
            value: formatNumber(dataset?.event_count || 0),
            note: '含首次检测与返修复测',
          },
          {
            icon: Rows3,
            label: '首次检测',
            value: formatNumber(dataset?.first_attempt_count || 0),
            note: '算一次通过率只用这一部分',
          },
          {
            icon: Boxes,
            label: '复测记录',
            value: formatNumber(dataset?.retest_count || 0),
            note: '返修后的重检，不重复计算',
          },
          {
            icon: CalendarDays,
            label: '数据覆盖',
            value: dataset
              ? `${dataset.start_date.slice(5)} — ${dataset.end_date.slice(5)}`
              : '—',
            note:
              dataset?.start_date.slice(0, 4) +
              ' 年 · ' +
              (dataset?.products.length || 0) +
              ' 种产品 / ' +
              (dataset?.operations.length || 0) +
              ' 道工序',
          },
        ].map(({ icon: Icon, label, value, note }) => (
          <div className="stat-card" key={label}>
            <div>
              <span>{label}</span>
              <Icon size={17} />
            </div>
            <strong>{value}</strong>
            <small>{note}</small>
          </div>
        ))}
      </div>
      <section className="dataset-banner">
        <div className="dataset-symbol">
          <Database size={24} />
        </div>
        <div className="dataset-banner-main">
          <h2>
            {dataset?.name || '数据加载中'}
            <span className="simulation-label">产线台账</span>
          </h2>
          <p>
            第 {dataset?.version || 1} 版 <span>·</span>{' '}
            {dataset?.created_at ? dateLabel(dataset.created_at) : ''} 导入{' '}
            <span>·</span> 每次导入单独存档，历史分析随时复查
          </p>
        </div>
        <select
          aria-label="选择数据集"
          value={dataset?.id || ''}
          onChange={(e) => {
            setDatasetId(e.target.value);
            setPage(1);
            // 换数据集后旧的产品/工序筛选可能不存在，重置避免查出空表
            setProduct('');
            setOperation('');
          }}
        >
          {datasets.map((d) => (
            <option key={d.id} value={d.id}>
              {d.name} · 第 {d.version} 版
            </option>
          ))}
        </select>
        <button
          className="text-button"
          onClick={() => startAnalysis(dataset?.id)}
        >
          去问 AI
          <ArrowUpRight size={15} />
        </button>
      </section>
      <div className="page-tabs">
        {[
          ['overview', '数据概览'],
          ['records', '检测明细'],
          ['connections', '系统对接'],
        ].map(([id, name]) => (
          <button
            className={tab === id ? 'active' : ''}
            onClick={() => setTab(id)}
            key={id}
          >
            {name}
          </button>
        ))}
      </div>
      {tab === 'overview' && (
        <>
          <DataHealthPanel
            health={health}
            loading={healthLoading}
            onRecheck={() => setHealthTick((n) => n + 1)}
          />
          <div className="data-charts">
            <section className="surface">
              <div className="section-line">
                <div>
                  <h3>各工序一次通过率</h3>
                  <p className="subtle">和上一个同样长的周期比</p>
                </div>
                <select
                  aria-label="图表产品"
                  value={chartProduct}
                  onChange={(e) => setChartProduct(e.target.value)}
                >
                  {(dataset?.products || []).map((p) => (
                    <option value={p} key={p}>
                      产品 {p}
                    </option>
                  ))}
                </select>
              </div>
              <ComparisonBars rows={metrics?.rows || []} />
              <div className="chart-legend">
                <span>
                  <i />
                  本期
                </span>
                <span>
                  <i className="pale" />
                  前期
                </span>
              </div>
            </section>
            <section className="surface">
              <div className="section-line">
                <div>
                  <h3>每日趋势</h3>
                  <p className="subtle">首次通过件数 / 首次检测件数</p>
                </div>
                <span className="tag small">每日</span>
              </div>
              <TrendChart points={trend} />
            </section>
          </div>
          {false && (
            <section className="surface dataset-description">
              <div>
                <h3>关于这份台账</h3>
                <p>
                  这份台账覆盖多种产品、多道工序、多台设备、两个班次，第二周出现过一次设备异常，
                  一次通过率随之明显下滑。你可以顺着「整体下滑 → 哪道工序 → 哪台设备」一路查下去，
                  看系统怎么把原因收缩到一台设备上。
                </p>
              </div>
              <div className="expected-results">
                <span>试试这样看</span>
                <strong>驾驶舱：A 产品 S2 工序 <b>明显下滑</b></strong>
                <strong>点「让 AI 查到底」：定位到 <b>E2 设备</b></strong>
                <strong>异常闭环：一键建单，到期复验</strong>
              </div>
            </section>
          )}
        </>
      )}
      {tab === 'records' && (
        <section className="surface records-surface">
          <div className="section-line">
            <div>
              <h3>检测明细</h3>
              <p className="subtle">
                {formatNumber(preview?.total || 0)} 条匹配记录 · 每页 12 条
              </p>
            </div>
            <div className="button-group">
              <select
                aria-label="按产品筛选"
                value={product}
                onChange={(e) => {
                  setProduct(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">全部产品</option>
                {dataset?.products.map((p) => (
                  <option key={p} value={p}>
                    产品 {p}
                  </option>
                ))}
              </select>
              <select
                aria-label="按工序筛选"
                value={operation}
                onChange={(e) => {
                  setOperation(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">全部工序</option>
                {dataset?.operations.map((p) => (
                  <option key={p} value={p}>
                    {p} 工序
                  </option>
                ))}
              </select>
            </div>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  {[
                    '检测日期',
                    '单件编号',
                    '产品',
                    '工序',
                    '设备',
                    '批次',
                    '检测次数',
                    '结果',
                  ].map((h) => (
                    <th key={h}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {preview?.rows.map((row, i) => (
                  <tr key={String(row.event_id ?? `${row.unit_id}-${i}`)}>
                    <td>{row.event_date}</td>
                    <td className="mono">{row.unit_id}</td>
                    <td>{row.product_id}</td>
                    <td>{row.operation_id}</td>
                    <td>{row.equipment_id}</td>
                    <td className="mono">{row.batch_id}</td>
                    <td>
                      {row.attempt === 1 ? (
                        <span className="subtle">首次检测</span>
                      ) : (
                        <span>第 {row.attempt} 次</span>
                      )}
                    </td>
                    <td>
                      <span
                        className={`result-badge ${row.result === 'PASS' ? 'pass' : 'fail'}`}
                      >
                        {row.result === 'PASS' ? '通过' : '未通过'}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!preview && <div className="empty-small">正在加载记录…</div>}
            {preview && !preview.rows.length && (
              <div className="empty-small">
                当前筛选条件下没有检测记录，试着放宽产品 / 工序筛选。
              </div>
            )}
          </div>
          <div className="pagination">
            <span>
              第 {page} / {Math.max(1, Math.ceil((preview?.total || 0) / 12))}{' '}
              页
            </span>
            <button
              aria-label="上一页"
              disabled={page <= 1}
              onClick={() => setPage(page - 1)}
            >
              <ChevronLeft size={16} />
            </button>
            <button
              aria-label="下一页"
              disabled={!preview || page * 12 >= preview.total}
              onClick={() => setPage(page + 1)}
            >
              <ChevronRight size={16} />
            </button>
          </div>
        </section>
      )}
      {tab === 'connections' && (
        <div className="connections-grid">
          <section className="surface">
            <div className="section-line">
              <div>
                <h3>数据怎么进来</h3>
                <p className="subtle">三条路，挑最省事的一条；不管走哪条，校验和存档规则完全一样</p>
              </div>
              <Plug size={18} />
            </div>
            {sources.map((s) => (
              <div className="source-row" key={s.id}>
                <div className="source-icon">
                  {s.kind === 'file' ? (
                    <FileSpreadsheet size={19} />
                  ) : s.kind === 'push' ? (
                    <Code2 size={19} />
                  ) : (
                    <Database size={19} />
                  )}
                </div>
                <div>
                  <strong>{s.id === 'demo' ? '产线检测台账（内置）' : s.name}</strong>
                  <small>
                    {s.id === 'demo'
                      ? '系统里已有的产线台账，可直接用于分析'
                      : s.kind === 'file'
                        ? '从检测设备或台账系统导出后，直接拖进来'
                        : s.kind === 'push'
                          ? '检测设备判完就推过来，不用人工导出'
                          : '由实施同事按你们现有系统定制对接'}
                  </small>
                </div>
                <span
                  className={`source-status ${s.status === 'ready' ? 'ready' : ''}`}
                >
                  {s.status === 'ready' ? '现在可用' : '可定制'}
                </span>
              </div>
            ))}
          </section>
          <section className="surface interface-guide">
            <Code2 size={25} />
            <h3>需要和现有系统打通？</h3>
            <p>
              检测设备、MES、ERP 里的数据不用手工搬。系统对外提供标准接收方式，
              数据进来后同样做校验、同样留版本，和手工导入的结果完全一致。
            </p>
            <details className="interface-detail">
              <summary>给 IT 同事的技术信息</summary>
              <div>
                <span>整批推送</span>
                <code>POST /api/datasets/ingest</code>
                <span>按来源定时同步</span>
                <code>POST /api/sources/&#123;来源&#125;/sync</code>
                <span>字段要求</span>
                <code>与「数据接入」页的模板一致</code>
              </div>
            </details>
            <p className="interface-foot">
              把这段转给 IT 同事即可；没有开发资源时，用文件导入也能完成同样的分析。
            </p>
          </section>
        </div>
      )}
      <div className="data-footer">
        <ShieldNotice />
        一次通过率 = 一次就合格的件数 ÷ 首次检测的件数，按工序分别计算；返修后才合格的不算。
      </div>
    </div>
  );
}
function ShieldNotice() {
  return <CheckCircle2 size={14} />;
}
