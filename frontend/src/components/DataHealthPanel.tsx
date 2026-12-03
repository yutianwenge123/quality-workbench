import {
  CheckCircle2,
  AlertTriangle,
  XCircle,
  LoaderCircle,
  Stethoscope,
  RotateCw,
  Lightbulb,
} from 'lucide-react';
import type { DataHealth, HealthCheck } from '../types';

const ICONS: Record<string, typeof CheckCircle2> = {
  pass: CheckCircle2,
  warn: AlertTriangle,
  fail: XCircle,
};

const LABEL: Record<string, string> = {
  pass: '通过',
  warn: '注意',
  fail: '需处理',
};

/**
 * 数据体检面板：在给结论之前，先确认这份数据本身可靠。
 * 全部结论来自确定性检查，不依赖模型。
 */
export default function DataHealthPanel({
  health,
  loading,
  onRecheck,
}: {
  health: DataHealth | null;
  loading: boolean;
  onRecheck: () => void;
}) {
  const failing = (health?.checks || []).filter((c) => c.status !== 'pass');
  const passed = (health?.checks || []).filter((c) => c.status === 'pass').length;
  const total = health?.checks.length || 0;
  const tone =
    !health || health.score >= 90
      ? 'ok'
      : health.score >= 75
        ? 'warn'
        : 'bad';
  return (
    <section className={`health-panel tone-${tone}`}>
      <div className="health-head">
        <div className="health-score" aria-label={`数据健康分 ${health?.score ?? '--'}`}>
          <svg viewBox="0 0 44 44" aria-hidden="true">
            <circle className="ring-bg" cx="22" cy="22" r="18" />
            <circle
              className="ring-fg"
              cx="22"
              cy="22"
              r="18"
              strokeDasharray={`${((health?.score ?? 0) / 100) * 113.1} 113.1`}
            />
          </svg>
          <strong>{loading && !health ? '—' : (health?.score ?? '—')}</strong>
        </div>
        <div className="health-title">
          <div className="section-line">
            <div>
              <h3>
                <Stethoscope size={16} />
                数据体检
                <span className={`health-grade ${tone}`}>
                  {health?.grade || '检查中'}
                </span>
              </h3>
              <p className="subtle">
                {health
                  ? health.summary
                  : '正在核对重复记录、日期连续性与覆盖情况…'}
              </p>
            </div>
            <div className="health-tools">
              {total > 0 && (
                <span className="health-count">
                  {passed}/{total} 项通过
                </span>
              )}
              <button
                className="icon-button"
                aria-label="重新体检"
                onClick={onRecheck}
                disabled={loading}
              >
                {loading ? (
                  <LoaderCircle size={15} className="spin" />
                ) : (
                  <RotateCw size={15} />
                )}
              </button>
            </div>
          </div>
        </div>
      </div>
      {!!failing.length && (
        <div className="health-issues">
          {failing.map((check: HealthCheck) => {
            const Icon = ICONS[check.status] || AlertTriangle;
            return (
              <div className={`health-row ${check.status}`} key={check.id}>
                <Icon size={15} />
                <div>
                  <strong>
                    {check.name}
                    <span>{LABEL[check.status] || ''}</span>
                  </strong>
                  <p>{check.detail}</p>
                  <small>{check.hint}</small>
                </div>
              </div>
            );
          })}
        </div>
      )}
      {!!(health?.insights || []).length && (
        <div className="health-insights">
          {(health?.insights || []).map((item) => (
            <div className="health-insight" key={item.title}>
              <Lightbulb size={15} />
              <div>
                <strong>{item.title}</strong>
                <p>{item.detail}</p>
                <small>{item.hint}</small>
              </div>
            </div>
          ))}
        </div>
      )}
      {health && !failing.length && (
        <p className="health-clean">
          <CheckCircle2 size={14} />
          重复、孤立复测、日期缺口、覆盖缺口、量级突变等检查均未发现问题，这份数据可以放心用于分析。
        </p>
      )}
    </section>
  );
}
