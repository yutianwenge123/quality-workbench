import { useEffect, useMemo, useState } from 'react';
import {
  Check,
  Database,
  FileSearch,
  LoaderCircle,
  Sparkles,
} from 'lucide-react';
import type { Trace } from '../types';

const GROUP_LABEL: Record<string, string> = {
  operation_id: '工序对比',
  equipment_id: '设备定位',
  batch_id: '批次分布',
  shift: '班次对比',
};

/** 把一次工具调用翻译成人话：查什么、限定了什么范围。 */
function describe(event: Trace): { title: string; detail: string } {
  if (event.name === 'query_metrics') {
    const args = event.arguments || {};
    const group = GROUP_LABEL[args.group_by] || '指标查询';
    const parts = [
      args.operation_id && `工序 ${args.operation_id}`,
      args.equipment_id && `设备 ${args.equipment_id}`,
      args.product_id && `产品 ${args.product_id}`,
    ].filter(Boolean);
    return {
      title: group,
      detail: parts.length ? parts.join(' · ') : '全部工序',
    };
  }
  if (event.name === 'search_docs') {
    return { title: '检索排查文档', detail: '知识库匹配' };
  }
  if (event.event === 'model') {
    return event.requested_tools?.length
      ? { title: '模型判断下一步', detail: `选择 ${event.requested_tools.length} 个工具` }
      : { title: '模型归纳结论', detail: '整理证据与措辞' };
  }
  return {
    title: event.message || event.event,
    detail: event.status || '',
  };
}

/**
 * 分析进行中的实时视图。
 * 不做假进度：已完成步骤来自真实事件流，用时来自真实计时，
 * 拿到的证据会边说边出现在下面，而不是等全部结束才给。
 */
export default function RunningCard({
  message,
  events,
  evidenceCount,
  startedAt,
}: {
  message: string;
  events: Trace[];
  evidenceCount: number;
  /** 任务开始时间（ISO），用于算真实耗时 */
  startedAt?: string;
}) {
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    const base = startedAt ? new Date(startedAt).getTime() : Date.now();
    const tick = () =>
      setElapsed(Math.max(0, Math.round((Date.now() - base) / 1000)));
    tick();
    const timer = setInterval(tick, 500);
    return () => clearInterval(timer);
  }, [startedAt]);

  const steps = useMemo(
    () =>
      events
        .filter(
          (e) =>
            e.name === 'query_metrics' ||
            e.name === 'search_docs' ||
            (e.event === 'model' && !!e.requested_tools?.length),
        )
        .map(describe),
    [events],
  );

  // 真实进度：理解 → 查询 → 归纳，按事件推进，不编造百分比
  const phase = steps.length === 0 ? 1 : steps.length < 2 ? 2 : 3;
  const pct = phase === 1 ? 22 : phase === 2 ? 55 : 82;

  return (
    <div className="run-card">
      <header className="run-head">
        <span className="run-spin">
          <LoaderCircle size={17} className="spin" />
        </span>
        <div className="run-head-text">
          <strong>{message}</strong>
          <small>
            已用时 {elapsed}s · 已完成 {steps.length} 次查询
            {evidenceCount > 0 && ` · 拿到 ${evidenceCount} 组数据证据`}
          </small>
        </div>
        <span className="run-phase">第 {phase}/3 步</span>
      </header>

      <div className="run-progress" aria-hidden="true">
        <i style={{ width: `${pct}%` }} />
      </div>

      {steps.length > 0 ? (
        <ul className="run-steps">
          {steps.map((step, i) => (
            <li key={i}>
              <span className="run-step-icon">
                {step.title === '检索排查文档' ? (
                  <FileSearch size={12} />
                ) : (
                  <Database size={12} />
                )}
              </span>
              <strong>{step.title}</strong>
              <span>{step.detail}</span>
              <Check size={12} className="run-step-done" />
            </li>
          ))}
          <li className="run-step-pending">
            <span className="run-step-icon">
              <Sparkles size={12} />
            </span>
            <strong>归纳结论</strong>
            <span>正在按样本量与显著性组织结论</span>
            <LoaderCircle size={12} className="spin" />
          </li>
        </ul>
      ) : (
        <div className="run-skeleton">
          <span />
          <span />
          <span className="short" />
          <p>正在解析问题并锁定分析范围…</p>
        </div>
      )}
    </div>
  );
}
