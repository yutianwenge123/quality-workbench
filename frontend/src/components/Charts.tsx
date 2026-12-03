import type { MetricRow, TrendPoint } from '../types';
import { percent } from '../api';

/**
 * 良率普遍在 90% 以上，直接按 0–100% 画条几乎一样长，看不出差别。
 * 这里按本组数据的最小/最大值留出边距做区间放大，形状才说明问题。
 */
function makeScale(rows: MetricRow[]) {
  const values = rows
    .flatMap((r) => [r.current_yield, r.previous_yield])
    .filter((v): v is number => v != null);
  if (!values.length) return () => 0;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = Math.max(max - min, 0.02); // 差 <2pp 时也给一点形态
  const low = Math.max(0, min - span * 0.35);
  const high = Math.min(1, max + span * 0.15);
  return (value: number | null | undefined) => {
    if (value == null) return 0;
    if (high <= low) return 0.5;
    return Math.min(1, Math.max(0.04, (value - low) / (high - low)));
  };
}

export function ComparisonBars({
  rows,
  formatLabel,
}: {
  rows: MetricRow[];
  /** 把规范编码（S2/E2）换成可读名称 */
  formatLabel?: (value: string) => string;
}) {
  const scale = makeScale(rows);
  if (!rows.length) return <div className="empty-small">此范围没有检测记录</div>;
  return (
    <div className="cmp-table">
      <div className="cmp-head">
        <span>分组</span>
        <span>本期 / 前期</span>
        <span>本期</span>
        <span>变化</span>
        <span>样本</span>
      </div>
      {rows.map((row) => {
        const dropped = (row.delta_pp ?? 0) < 0;
        return (
          <div className="cmp-row" key={row.group_value}>
            <span
              className="cmp-label"
              title={formatLabel ? formatLabel(row.group_value) : row.group_value}
            >
              {formatLabel ? formatLabel(row.group_value) : row.group_value}
            </span>
            <div className="cmp-tracks">
              <div className="cmp-track">
                <i
                  style={{ width: `${scale(row.current_yield) * 100}%` }}
                  className={dropped ? 'fill negative' : 'fill'}
                />
                <b className="cmp-tip">{percent(row.current_yield)}</b>
              </div>
              <div className="cmp-track prev">
                <i
                  style={{ width: `${scale(row.previous_yield) * 100}%` }}
                  className="fill"
                />
              </div>
            </div>
            <strong className={dropped ? 'cmp-value negative-text' : 'cmp-value'}>
              {percent(row.current_yield)}
            </strong>
            <em className={dropped ? 'cmp-delta negative-text' : 'cmp-delta'}>
              {row.delta_pp == null
                ? '无上期数据'
                : `${row.delta_pp > 0 ? '+' : ''}${row.delta_pp.toFixed(1)} 个点`}
            </em>
            <span className="cmp-n">{row.current_inspected.toLocaleString()}</span>
          </div>
        );
      })}
      <div className="cmp-foot">
        <small>上面一条是这一期，下面是上一期；条形只用来比高低，具体数值看右边。</small>
      </div>
    </div>
  );
}

export function TrendChart({ points }: { points: TrendPoint[] }) {
  const dates = [...new Set(points.map((p) => p.event_date))];
  const operations = [...new Set(points.map((p) => p.operation_id))];
  if (!points.length)
    return <div className="chart-empty">此时间范围暂无首检数据</div>;
  const width = 680,
    height = 190,
    left = 42,
    right = 18,
    top = 18,
    bottom = 35;
  const x = (i: number) =>
    left +
    (width - left - right) *
      (dates.length === 1 ? 0.5 : i / (dates.length - 1));
  const y = (value: number) => top + (height - top - bottom) * (1 - value);
  return (
    <div className="trend-chart">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label="各工序每日一次通过率趋势"
      >
        {[0, 0.25, 0.5, 0.75, 1].map((n) => (
          <g key={n}>
            <line
              x1={left}
              y1={y(n)}
              x2={width - right}
              y2={y(n)}
              stroke="var(--line-2)"
              strokeDasharray="3 4"
            />
            <text x={left - 9} y={y(n) + 4} textAnchor="end">
              {n * 100}%
            </text>
          </g>
        ))}
        {operations.map((op, j) => {
          const data = points.filter((p) => p.operation_id === op);
          const color = j === 0 ? 'var(--chart-1)' : 'var(--chart-2)';
          return (
            <g key={op}>
              <polyline
                points={data
                  .map((p) => `${x(dates.indexOf(p.event_date))},${y(p.yield)}`)
                  .join(' ')}
                fill="none"
                stroke={color}
                strokeWidth="2.5"
                strokeLinejoin="round"
              />
              {data.map((p) => (
                <circle
                  key={p.event_date}
                  cx={x(dates.indexOf(p.event_date))}
                  cy={y(p.yield)}
                  r="3.8"
                  fill="var(--surface-solid)"
                  stroke={color}
                  strokeWidth="2"
                >
                  <title>
                    {p.event_date} · {op}: {percent(p.yield)}
                  </title>
                </circle>
              ))}
            </g>
          );
        })}
        {dates
          .filter(
            (_, i) =>
              dates.length <= 8 || i % Math.ceil(dates.length / 8) === 0,
          )
          .map((d) => (
            <text
              key={d}
              x={x(dates.indexOf(d))}
              y={height - 10}
              textAnchor="middle"
            >
              {d.slice(5)}
            </text>
          ))}
      </svg>
      <div className="chart-legend">
        {operations.map((op, i) => (
          <span key={op}>
            <i
              style={{
                background: i === 0 ? 'var(--chart-1)' : 'var(--chart-2)',
              }}
            />
            {op} 工序
          </span>
        ))}
      </div>
    </div>
  );
}
