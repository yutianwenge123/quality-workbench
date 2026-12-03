import { useCallback, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  RefreshCw,
  Upload,
  X,
} from 'lucide-react';
import type { Dataset, ImportReport } from '../types';
import { api, formatNumber } from '../api';

const FIELDS: { key: string; label: string; required: boolean; hint: string }[] = [
  { key: 'unit_id', label: '单件编号', required: true, hint: '同一件产品的唯一标识（条码/SN/件号）' },
  { key: 'product_id', label: '产品', required: true, hint: '产品/机型/料号' },
  { key: 'operation_id', label: '工序', required: true, hint: '工序/工站/制程名称' },
  { key: 'equipment_id', label: '设备', required: true, hint: '设备/机台编号' },
  { key: 'batch_id', label: '批次', required: true, hint: '生产批次/批号' },
  { key: 'event_date', label: '检测日期', required: true, hint: '支持 2026-10-12、2026/10/12、Excel 日期' },
  { key: 'result', label: '检测结果', required: true, hint: '合格/不合格、PASS/FAIL、OK/NG' },
  { key: 'attempt', label: '检测次数', required: false, hint: '留空按 1（首次检测）处理' },
  { key: 'defect_code', label: '缺陷类型', required: false, hint: '填了才能做缺陷帕累托分析' },
  { key: 'shift', label: '班次', required: false, hint: '填了才能做班组对比' },
];

type Props = {
  onError: (message: string) => void;
  onImported: (dataset: Dataset) => void;
  openOverview: () => void;
  openWorkbench: () => void;
};

export default function DataImport({ onError, onImported, openOverview, openWorkbench }: Props) {
  const [file, setFile] = useState<File | null>(null);
  const [report, setReport] = useState<ImportReport | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [append, setAppend] = useState(false);
  const [done, setDone] = useState<Dataset | null>(null);
  const [dragging, setDragging] = useState(false);
  const [name, setName] = useState('');
  const inputRef = useRef<HTMLInputElement>(null);

  const run = useCallback(
    async (target: File, nextMapping: Record<string, string>) => {
      setBusy(true);
      try {
        const result = await api.importTable(target, { dryRun: true, mapping: nextMapping });
        setReport(result);
        setMapping(result.mapping || {});
      } catch (e) {
        onError((e as Error).message);
      } finally {
        setBusy(false);
      }
    },
    [onError],
  );

  const pick = useCallback(
    (target: File | null) => {
      if (!target) return;
      if (target.size > 40 * 1024 * 1024) {
        onError('文件超过 40MB，请拆分后再导入');
        return;
      }
      setFile(target);
      setReport(null);
      setDone(null);
      setMapping({});
      setName(target.name.replace(/\.[^.]+$/, ''));
      void run(target, {});
    },
    [onError, run],
  );

  const commit = async () => {
    if (!file) return;
    setBusy(true);
    try {
      const result = await api.importTable(file, { dryRun: false, mapping, append, name: name.trim() || undefined });
      if (result.dataset) {
        setDone(result.dataset);
        onImported(result.dataset);
        setReport(result);
      } else {
        setReport(result);
        onError(result.message || '导入未完成');
      }
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const reset = () => {
    setFile(null);
    setReport(null);
    setMapping({});
    setDone(null);
    setName('');
    if (inputRef.current) inputRef.current.value = '';
  };

  const stats = report?.stats;
  const issueErrors = report?.issues.filter((i) => i.level === 'error') || [];

  return (
    <div className="import-page">
      <header className="ov-head">
        <div>
          <h1>数据接入</h1>
          <p>
            把手上的检测台账导进来，系统自动认列、逐行检查、指出第几行有问题。
            列名不用改，中文英文和常见写法都认。
          </p>
        </div>
        <div className="ov-actions">
          <a href="/api/data/template.csv">
            <Download size={14} /> 下载模板
          </a>
        </div>
      </header>

      {!file && (
        <>
          <div className="import-intro">
            <div
              className={`dropzone ${dragging ? 'dragging' : ''}`}
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragging(false);
                pick(e.dataTransfer.files?.[0] || null);
              }}
              onClick={() => inputRef.current?.click()}
            >
              <FileSpreadsheet size={30} />
              <strong>把检测台账拖到这里，或点击选择文件</strong>
              <span>Excel（.xlsx）、CSV、TSV 都行，单次最多 10 万行</span>
              <input
                ref={inputRef}
                type="file"
                accept=".csv,.tsv,.txt,.xlsx"
                hidden
                onChange={(e) => pick(e.target.files?.[0] || null)}
              />
            </div>

            <aside className="import-guide">
              <h2>表格里要有这几列</h2>
              <ul className="import-cols required">
                {FIELDS.filter((f) => f.required).map((field) => (
                  <li key={field.key}>
                    <b>{field.label}</b>
                    <span>{field.hint}</span>
                  </li>
                ))}
              </ul>
              <h3>有的话，能多看出几层问题</h3>
              <ul className="import-cols">
                {FIELDS.filter((f) => !f.required).map((field) => (
                  <li key={field.key}>
                    <b>{field.label}</b>
                    <span>{field.hint}</span>
                  </li>
                ))}
              </ul>
              <p className="import-guide-note">
                列名不用改成系统的叫法：「工单号 / SN / 条码」「日期 / 检测时间」这类常见写法都能自动认出来，
                认错了在下一步手工指定就行。
              </p>
              <div className="import-guide-actions">
                <a href="/api/data/template.csv">
                  <Download size={14} /> 下载空白模板
                </a>
                <a href="/api/data/sample.csv">
                  <FileSpreadsheet size={14} /> 下载示例台账
                </a>
              </div>
            </aside>
          </div>

          <ol className="import-steps">
            <li>
              <span>1</span>
              <div>
                <strong>选文件</strong>
                <p>拖进来就行，不用先整理格式。</p>
              </div>
            </li>
            <li>
              <span>2</span>
              <div>
                <strong>核对列</strong>
                <p>系统自动把列对上，逐行检查，指出第几行有问题。</p>
              </div>
            </li>
            <li>
              <span>3</span>
              <div>
                <strong>确认导入</strong>
                <p>存成一个独立版本，随后就能看驾驶舱、问 AI。</p>
              </div>
            </li>
          </ol>

          <div className="import-faq">
            <h2>导入前常问的几件事</h2>
            <details>
              <summary>手上还没有台账，能先看看效果吗？</summary>
              <p>
                可以。先下载上面的示例台账，再拖回来走一遍导入流程，
                导入完成就能看到这份数据的完整分析；
                <button type="button" className="link-button" onClick={openOverview}>
                  打开质量驾驶舱
                </button>
                就是分析结果。
              </p>
            </details>
            <details>
              <summary>同一次检测有返修后复测，怎么填？</summary>
              <p>
                复测单独占一行，「单件编号」和前面保持一致，「检测次数」填 2。
                系统只把第 1 次算进一次通过率，复测单独统计，不会重复计算。
              </p>
            </details>
            <details>
              <summary>日期格式有要求吗？</summary>
              <p>
                2026-10-20、2026/10/20、2026年10月20日，以及 Excel 里的日期格式都能识别。
                缺日期或日期写错的行会被单独列出来，不会悄悄丢掉。
              </p>
            </details>
            <details>
              <summary>导错了怎么办？</summary>
              <p>
                旧版本不会被改写，再导一份新的就是新版本，之前的分析记录仍然能对照查看。
              </p>
            </details>
          </div>
        </>
      )}

      {file && (
        <>
          <div className="import-file">
            <FileSpreadsheet size={16} />
            <strong>{file.name}</strong>
            <span>{(file.size / 1024).toFixed(0)} KB</span>
            {report && <span className="tag small">已识别表头</span>}
            <button className="icon-button" onClick={reset} aria-label="移除文件">
              <X size={14} />
            </button>
          </div>

          {stats && (
            <section className="kpi-grid import-kpis">
              <Mini label="总行数" value={formatNumber(stats.rows)} />
              <Mini label="可导入" value={formatNumber(stats.valid)} tone="ok" />
              <Mini label="问题行" value={formatNumber(stats.invalid)} tone={stats.invalid ? 'bad' : ''} />
              <Mini label="首次检测" value={formatNumber(stats.first_attempts || 0)} />
              <Mini label="复测" value={formatNumber(stats.retests || 0)} />
              <Mini
                label="时间范围"
                value={stats.date_min ? `${stats.date_min} ~ ${stats.date_max}` : '—'}
                small
              />
            </section>
          )}

          {report && report.missing_required.length > 0 && (
            <div className="import-alert">
              <AlertTriangle size={16} />
              <div>
                <strong>有必填列没有对上</strong>
                <p>{report.message}</p>
              </div>
            </div>
          )}

          {report && (
            <section className="ov-panel import-map">
              <header>
                <h2>列对应关系</h2>
                <span className="ov-hint">系统已自动对上，认错了可以手工改；改完点「重新检查」</span>
              </header>
              <div className="map-grid">
                {FIELDS.map((field) => (
                  <label key={field.key} className={field.required ? 'required' : ''}>
                    <span>
                      {field.label}
                      {field.required && <em>*</em>}
                    </span>
                    <select
                      value={mapping[field.key] || ''}
                      onChange={(e) => {
                        const next = { ...mapping };
                        if (e.target.value) next[field.key] = e.target.value;
                        else delete next[field.key];
                        setMapping(next);
                      }}
                    >
                      <option value="">（不使用）</option>
                      {(report.headers || []).map((header) => (
                        <option key={header} value={header}>
                          {header}
                        </option>
                      ))}
                    </select>
                    <small>{field.hint}</small>
                  </label>
                ))}
              </div>
              <div className="map-actions">
                <label className="name-field" title="导入后在「数据中心」按这个名字找到它">
                  <span>给这份数据起个名字</span>
                  <input
                    type="text"
                    value={name}
                    maxLength={40}
                    placeholder="例如：10月三车间台账"
                    onChange={(e) => setName(e.target.value)}
                  />
                </label>
                <label className="append-toggle" title="车间每天导一份当天台账时勾上，趋势才连续">
                  <input
                    type="checkbox"
                    checked={append}
                    onChange={(e) => setAppend(e.target.checked)}
                  />
                  <span>追加到同名数据集</span>
                </label>
                <button onClick={() => file && void run(file, mapping)} disabled={busy}>
                  <RefreshCw size={14} className={busy ? 'spin' : ''} /> 重新检查
                </button>
                <button
                  className="primary"
                  onClick={() => void commit()}
                  disabled={busy || !report.ok || !!done}
                >
                  <Upload size={14} /> 确认导入 {stats ? formatNumber(stats.valid) : ''} 行
                </button>
              </div>
            </section>
          )}

          {issueErrors.length > 0 && (
            <section className="ov-panel">
              <header>
                <h2>
                  <AlertTriangle size={15} /> 需要修的问题（{report?.issue_summary?.error || issueErrors.length} 条）
                </h2>
                <span className="ov-hint">其余有效行仍可导入；修好源表后重新上传即可</span>
              </header>
              <div className="issue-list">
                {issueErrors.slice(0, 40).map((issue, index) => (
                  <div className="issue-row" key={`${issue.row}-${index}`}>
                    <span className="issue-row-no">{issue.row > 1 ? `第 ${issue.row} 行` : '整体'}</span>
                    <span>{issue.message}</span>
                    {issue.unit_id && <em>{issue.unit_id}</em>}
                  </div>
                ))}
                {issueErrors.length > 40 && (
                  <div className="issue-more">仅显示前 40 条，共 {issueErrors.length} 条</div>
                )}
              </div>
            </section>
          )}

          {report && report.preview?.length > 0 && (
            <section className="ov-panel">
              <header>
                <h2>确认一下导入后的样子</h2>
                <span className="ov-hint">下面是前 {report.preview.length} 条</span>
              </header>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>单件</th>
                      <th>产品</th>
                      <th>工序</th>
                      <th>设备</th>
                      <th>批次</th>
                      <th>日期</th>
                      <th>次数</th>
                      <th>结果</th>
                      <th>缺陷</th>
                      <th>班次</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.preview.map((row, index) => (
                      <tr key={index}>
                        <td>{row.unit_id}</td>
                        <td>{row.product_id}</td>
                        <td>{row.operation_id}</td>
                        <td>{row.equipment_id}</td>
                        <td>{row.batch_id}</td>
                        <td>{row.event_date}</td>
                        <td>{row.attempt}</td>
                        <td>
                          <span className={`result-pill ${row.result === 'PASS' ? 'pass' : 'fail'}`}>
                            {row.result === 'PASS' ? '合格' : '不合格'}
                          </span>
                        </td>
                        <td>{row.defect_code || '—'}</td>
                        <td>{row.shift || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {done && (
            <div className="import-done">
              <CheckCircle2 size={20} />
              <div>
                <strong>已导入「{done.name}」第 {done.version} 版</strong>
                <p>
                  {formatNumber(done.event_count)} 条检测记录 · 产品 {done.products.length} 个 · 工序{' '}
                  {done.operations.length} 道 · 设备 {done.equipment.length} 台
                </p>
              </div>
              <button onClick={openOverview}>
                去驾驶舱 <ArrowRight size={14} />
              </button>
              <button onClick={openWorkbench}>直接问 AI</button>
            </div>
          )}
        </>
      )}
    </div>
  );
}

function Mini({
  label,
  value,
  tone,
  small,
}: {
  label: string;
  value: string;
  tone?: string;
  small?: boolean;
}) {
  return (
    <div className={`kpi mini ${tone || ''}`}>
      <div className="kpi-label">{label}</div>
      <strong className={small ? 'small' : ''}>{value}</strong>
    </div>
  );
}
