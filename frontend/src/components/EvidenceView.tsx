import { useState } from 'react';
import {
  ArrowDownToLine,
  Check,
  FileText,
  Workflow,
  ChevronRight,
  Database,
  AlertCircle,
} from 'lucide-react';
import type { Task, Evidence, FactoryMapping } from '../types';
import { downloadFile, percent } from '../api';
import { ComparisonBars } from './Charts';

const groupNames: Record<string, string> = {
  operation_id: '工序对比',
  equipment_id: '设备定位',
  batch_id: '批次分布',
};
const statusNames: Record<string, string> = {
  completed: '分析完成',
  failed: '分析未完成',
  clarification: '需要补充信息',
  interrupted: '分析已中断',
};

/** 把规范编码 S2/E2 补上用户自定义的工序/设备名称。 */
const labelOf = (
  labels: FactoryMapping | null | undefined,
  kind: 'operations' | 'equipment' | 'products',
  code?: string | null,
) => {
  if (!code) return '';
  const name = labels?.[kind]?.[code];
  return name && name !== code ? `${code}（${name}）` : code;
};

function MetricTable({
  item,
  labels,
}: {
  item: Evidence;
  labels?: FactoryMapping | null;
}) {
  const rows =
    item.rows?.filter(
      (r) => item.scope?.group_by !== 'batch_id' || r.current_inspected > 0,
    ) || [];
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>分组</th>
            <th>首检通过 / 总数</th>
            <th>本期一次通过率</th>
            <th>前期</th>
            <th>变化</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.group_value}>
              <td>
                {labelOf(
                  labels,
                  item.scope?.group_by === 'equipment_id'
                    ? 'equipment'
                    : item.scope?.group_by === 'operation_id'
                      ? 'operations'
                      : 'products',
                  r.group_value,
                ) || r.group_value}
              </td>
              <td>
                {r.current_passed} / {r.current_inspected}
              </td>
              <td className="numeric">{percent(r.current_yield)}</td>
              <td>{percent(r.previous_yield)}</td>
              <td className={(r.delta_pp ?? 0) < 0 ? 'negative-text' : ''}>
                {r.delta_pp == null
                  ? '无上期数据'
                  : `${r.delta_pp > 0 ? '+' : ''}${r.delta_pp.toFixed(1)} 个点`}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && <div className="empty-small">此范围没有检测记录</div>}
    </div>
  );
}

export default function EvidenceView({
  task,
  onFollowup,
  labels,
  onError,
}: {
  task: Task;
  onFollowup: (question: string) => void;
  /** 自定义产线映射：S1/S2、E1/E2 → 用户自己的工序/设备名 */
  labels?: FactoryMapping | null;
  onError?: (message: string) => void;
}) {
  const grab = (path: string, name: string) => {
    void downloadFile(path, name).catch((e) => onError?.((e as Error).message));
  };
  const [tab, setTab] = useState('overview');
  const metrics = task.evidence.filter((e) => e.scope);
  const docs = [
    ...new Map(
      task.evidence
        .flatMap((e) => e.documents || [])
        .map((d) => [d.evidence_id, d]),
    ).values(),
  ];
  const successful = task.status === 'completed';
  return (
    <div className="answer-card">
      <div className="answer-head">
        <span className={`answer-status ${successful ? '' : 'warning'}`}>
          {successful ? <Check size={13} /> : <AlertCircle size={13} />}{' '}
          {statusNames[task.status] || task.status}
        </span>
        <span className="subtle">
          {task.mode === 'offline'
            ? '内置分析引擎 · 未调用模型'
            : task.model
              ? `模型分析 · ${task.model}`
              : '模型分析'}
          {task.calls != null && ` · ${task.calls} 次工具查询`}
        </span>
      </div>
      <p className="answer-summary">{task.message}</p>
      {task.evidence.length > 0 && (
        <>
          <div className="result-tabs">
            {[
              ['overview', '分析结果'],
              ['data', '原始数据'],
              ['docs', `排查依据 ${docs.length}`],
              ['process', '执行记录'],
            ].map(([id, label]) => (
              <button
                key={id}
                className={tab === id ? 'active' : ''}
                onClick={() => setTab(id)}
              >
                {label}
              </button>
            ))}
            {task.report && (
              <span className="tabs-actions">
                <button
                  type="button"
                  onClick={() =>
                    grab(`/tasks/${task.id}/report?format=md`, `质量分析报告-${task.id.slice(0, 6)}.md`)
                  }
                >
                  <ArrowDownToLine size={13} />
                  下载报告
                </button>
                <button
                  type="button"
                  onClick={() =>
                    grab(`/tasks/${task.id}/report?format=html`, `质量分析报告-${task.id.slice(0, 6)}.html`)
                  }
                >
                  <FileText size={13} />
                  网页版
                </button>
              </span>
            )}
          </div>
          {tab === 'overview' && (
            <div className="result-overview">
              {metrics
                .filter((e) => e.scope?.group_by !== 'batch_id')
                .map((item, i) => {
                  const rows = item.rows || [];
                  const worst = [...rows].sort(
                    (a, b) => (a.delta_pp ?? 0) - (b.delta_pp ?? 0),
                  )[0];
                  const totalInspected = rows.reduce(
                    (sum, r) => sum + r.current_inspected,
                    0,
                  );
                  return (
                    <section className="evidence-chart" key={i}>
                      <div className="section-line">
                        <h4>
                          {groupNames[item.scope!.group_by]}
                          {item.scope?.operation_id &&
                            ` · ${labelOf(labels, 'operations', item.scope.operation_id)}`}
                          {item.scope?.equipment_id &&
                            ` / ${labelOf(labels, 'equipment', item.scope.equipment_id)}`}
                        </h4>
                        <span className="ev-meta">
                          {rows.length} 项 · {totalInspected.toLocaleString()} 件
                          {worst && worst.delta_pp != null && (
                            <b className={(worst.delta_pp ?? 0) < 0 ? 'neg' : ''}>
                              {worst.delta_pp < 0 ? '最大降幅 ' : '最大升幅 '}
                              {labelOf(
                                labels,
                                item.scope?.group_by === 'equipment_id'
                                  ? 'equipment'
                                  : 'operations',
                                worst.group_value,
                              ) || worst.group_value}
                              {worst.delta_pp > 0 ? '+' : ''}
                              {worst.delta_pp.toFixed(1)} 个点
                            </b>
                          )}
                        </span>
                      </div>
                      <ComparisonBars
                        rows={rows}
                        formatLabel={(value) =>
                          labelOf(
                            labels,
                            item.scope?.group_by === 'equipment_id'
                              ? 'equipment'
                              : 'operations',
                            value,
                          ) || value
                        }
                      />
                    </section>
                  );
                })}
              <p className="evidence-note">
                数据只能确认异常分布，设备故障或工艺原因需结合现场记录进一步验证。
              </p>
            </div>
          )}
          {tab === 'data' &&
            metrics.map((item, i) => (
              <section className="evidence-table" key={i}>
                <h4>
                  <Database size={14} />
                  {groupNames[item.scope!.group_by]}
                  {item.scope?.operation_id &&
                    ` · ${labelOf(labels, 'operations', item.scope.operation_id)}`}
                  {item.scope?.equipment_id &&
                    ` / ${labelOf(labels, 'equipment', item.scope.equipment_id)}`}{' '}
                  <span className="mono subtle">{item.evidence_id}</span>
                </h4>
                <MetricTable item={item} labels={labels} />
              </section>
            ))}
          {tab === 'docs' && (
            <div className="documents">
              {docs.length ? (
                docs.map((d) => (
                  <article key={d.evidence_id}>
                    <div className="doc-icon">
                      <FileText size={17} />
                    </div>
                    <div>
                      <h4>
                        {d.title} <span>v{d.version}</span>
                      </h4>
                      <p>{d.content}</p>
                      <small>
                        {d.section} · {d.evidence_id}
                      </small>
                    </div>
                  </article>
                ))
              ) : (
                <div className="empty-small">本次未检索到适用文档</div>
              )}
            </div>
          )}
        </>
      )}
      {tab === 'process' && (
        <div className="trace-list">
          {task.events.map((event, i) => (
            <div key={i}>
              <span className="trace-dot">
                <Workflow size={12} />
              </span>
              <section>
                <strong>
                  {event.name === 'query_metrics'
                    ? `查询${groupNames[event.arguments?.group_by || ''] || '质量指标'}`
                    : event.name === 'search_docs'
                      ? '检索排查文档'
                      : event.event === 'model'
                        ? event.requested_tools?.length
                          ? '模型选择分析工具'
                          : '模型结束分析'
                        : event.message || event.event}
                </strong>
                <small>
                  {event.name && event.arguments && (
                    <details className="trace-args">
                      <summary>查看查询条件</summary>
                      <code>{JSON.stringify(event.arguments, null, 2)}</code>
                    </details>
                  )}{' '}
                  {event.status && `· ${event.status}`}
                  {event.error_type && ` · ${event.error_type}`}
                  {event.message && ` · ${event.message}`}
                </small>
              </section>
            </div>
          ))}
        </div>
      )}
      {!task.report && (
        <div className="answer-footer">
          <button onClick={() => onFollowup(task.question)}>
            重新分析
            <ChevronRight size={14} />
          </button>
        </div>
      )}
    </div>
  );
}
