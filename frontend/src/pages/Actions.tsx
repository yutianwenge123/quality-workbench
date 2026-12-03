import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  CalendarClock,
  CheckCircle2,
  ClipboardList,
  Hammer,
  Loader2,
  Plus,
  RefreshCw,
  ShieldCheck,
  Trash2,
  Wrench,
  X,
} from 'lucide-react';
import { api, percent } from '../api';
import type {
  ActionBoard,
  ActionItem,
  Alert,
  Dataset,
  MaintenanceEvent,
} from '../types';

const DIMENSION_LABEL: Record<string, string> = {
  operation_id: '工序',
  equipment_id: '设备',
  product_id: '产品',
  shift: '班次',
  defect_code: '缺陷类型',
};

const STATUS_ORDER = ['open', 'analyzing', 'acting', 'verifying', 'closed'] as const;
const NEXT_STATUS: Record<string, { to: string; label: string } | null> = {
  open: { to: 'analyzing', label: '开始分析原因' },
  analyzing: { to: 'acting', label: '提交措施并执行' },
  acting: { to: 'verifying', label: '转入效果验证' },
  verifying: { to: 'closed', label: '人工确认关闭' },
  closed: null,
};
const SEVERITY_TEXT: Record<string, string> = { high: '高', medium: '中', low: '低' };
/** 时间只留到分钟：秒对车间没用，反而让一行字变长 */
const shortTime = (value?: string) => (value ? value.slice(5, 16) : '');
const KINDS = ['维护保养', '校准', '换型', '维修', '点检', '其他'];

type Props = {
  datasets: Dataset[];
  onError: (message: string) => void;
  /** 管理员才能忽略告警、删除维保记录；普通账号只读 */
  canManage: boolean;
};

export default function Actions({ datasets, onError, canManage }: Props) {
  const [datasetId, setDatasetId] = useState<string>('');
  const [board, setBoard] = useState<ActionBoard | null>(null);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [events, setEvents] = useState<MaintenanceEvent[]>([]);
  const [loading, setLoading] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [scanNote, setScanNote] = useState('');
  const [selected, setSelected] = useState<ActionItem | null>(null);
  const [detail, setDetail] = useState<ActionItem | null>(null);

  useEffect(() => {
    if (!datasetId && datasets.length) setDatasetId(datasets[0].id);
  }, [datasets, datasetId]);

  const dataset = useMemo(
    () => datasets.find((d) => d.id === datasetId) || null,
    [datasets, datasetId],
  );

  const load = useCallback(async () => {
    if (!datasetId) return;
    setLoading(true);
    try {
      const [b, a, m] = await Promise.all([
        api.actionBoard(datasetId),
        api.alerts(datasetId),
        api.maintenance(datasetId),
      ]);
      setBoard(b);
      setAlerts(a.alerts);
      setEvents(m.events);
    } catch (error) {
      onError((error as Error).message);
    } finally {
      setLoading(false);
    }
  }, [datasetId, onError]);

  useEffect(() => {
    setBoard(null);
    setAlerts([]);
    setEvents([]);
    setSelected(null);
    void load();
  }, [load]);

  useEffect(() => {
    if (!selected) {
      setDetail(null);
      return;
    }
    void api
      .action(selected.id)
      .then(setDetail)
      .catch((error: Error) => onError(error.message));
  }, [selected, onError]);

  const scan = async () => {
    if (!datasetId) return;
    setScanning(true);
    try {
      const result = await api.scanAlerts(datasetId, 7);
      setScanNote(
        `${result.summary} 本次新增 ${result.created} 条，更新 ${result.refreshed} 条。`,
      );
      await load();
    } catch (error) {
      onError((error as Error).message);
    } finally {
      setScanning(false);
    }
  };

  // 进入页面自动扫一遍：告警文案是扫描时落库的，不重扫会一直显示旧说法；
  // 纯 SQL 聚合，几十毫秒，失败也不打扰（用户仍可手动点「立即巡检」）。
  const autoScanned = useRef<Set<string>>(new Set());
  useEffect(() => {
    if (!datasetId || autoScanned.current.has(datasetId)) return;
    autoScanned.current.add(datasetId);
    void (async () => {
      try {
        const result = await api.scanAlerts(datasetId, 7);
        setScanNote(`${result.summary}（进入页面时已自动扫描一次）`);
        await load();
      } catch {
        /* 自动扫描失败时保持原样，手动巡检仍可用 */
      }
    })();
  }, [datasetId, load]);

  const makeItem = async (alert: Alert) => {
    try {
      const item = await api.createAction(datasetId, { signature: alert.signature });
      setSelected(item);
      await load();
    } catch (error) {
      onError((error as Error).message);
    }
  };

  const patch = async (payload: Record<string, unknown>) => {
    if (!selected) return;
    try {
      const item = await api.updateAction(selected.id, payload);
      setSelected(item);
      setDetail(item);
      await load();
    } catch (error) {
      onError((error as Error).message);
    }
  };

  const runVerify = async () => {
    if (!selected) return;
    try {
      const item = await api.verifyAction(selected.id, 7);
      setSelected(item);
      setDetail(item);
      await load();
    } catch (error) {
      onError((error as Error).message);
    }
  };

  if (!datasets.length) {
    return (
      <div className="act-empty">
        <ClipboardList size={26} />
        <h2>还没有数据集</h2>
        <p>先在「数据接入」导入检测台账，异常闭环才有可跟的对象。</p>
      </div>
    );
  }

  return (
    <div className="act-page">
      <header className="act-head">
        <div>
          <h1>
            <ShieldAlertIcon /> 异常闭环
          </h1>
          <p>
            系统把数据里的异常找出来，你定人、定时整改，到期再用同一把尺子量一遍，
            确认真好了才关单。发现问题到确认关闭，一条线走完。
          </p>
        </div>
        <div className="act-tools">
          <select value={datasetId} onChange={(event) => setDatasetId(event.target.value)}>
            {datasets.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
          <button className="act-scan" onClick={scan} disabled={scanning || !datasetId}>
            {scanning ? <Loader2 size={15} className="spin" /> : <RefreshCw size={15} />}
            立即巡检
          </button>
        </div>
      </header>

      {scanNote && <div className="act-note">{scanNote}</div>}

      <section className="act-pool">
        <header>
          <h2>
            <AlertTriangle size={15} /> 待处理信号
            <em>{alerts.length}</em>
          </h2>
          <span>
            每条信号都按固定规则从数据算出，不是 AI 猜的；点「建单」会把当时的水平一并存下来，
            之后用同一把尺子复验。
          </span>
        </header>
        {loading && !alerts.length ? (
          <div className="act-loading">
            <Loader2 size={16} className="spin" /> 正在读取…
          </div>
        ) : alerts.length === 0 ? (
          <div className="act-clear">
            <CheckCircle2 size={18} /> 当前没有待处理信号。点「立即巡检」重新扫描。
          </div>
        ) : (
          <ul className="act-alert-list">
            {alerts.map((alert) => (
              <li key={alert.id} className={`sev-${alert.severity}`}>
                <span className={`act-sev ${alert.severity}`}>{SEVERITY_TEXT[alert.severity]}</span>
                <div>
                  <strong>{alert.title}</strong>
                  <p>{alert.detail}</p>
                  <small>
                    {alert.state === 'converted'
                      ? '已建单'
                      : `首次发现 ${shortTime(alert.first_seen)} · 已出现 ${alert.hit_count} 次`}
                  </small>
                </div>
                <div className="act-alert-actions">
                  {alert.state === 'new' && (
                    <button onClick={() => makeItem(alert)}>
                      <Plus size={13} /> 建单
                    </button>
                  )}
                  {alert.state === 'converted' && alert.action_item_id && (
                    <button
                      className="ghost"
                      onClick={async () => {
                        const item = await api.action(alert.action_item_id as string);
                        setSelected(item);
                      }}
                    >
                      查看 <ArrowRight size={13} />
                    </button>
                  )}
                  {alert.state === 'new' && (
                    <button
                      className="ghost"
                      disabled={!canManage}
                      title={canManage ? '忽略这条告警' : '当前账号不能忽略告警'}
                      onClick={async () => {
                        await api.dismissAlert(alert.id);
                        await load();
                      }}
                    >
                      忽略
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="act-board">
        <header>
          <h2>
            <ClipboardList size={15} /> 行动项看板
          </h2>
          <span>
            共 {board?.total ?? 0} 项，未关闭 {board?.open_count ?? 0} 项
            {board?.overdue.length ? ` · 逾期 ${board.overdue.length} 项` : ''}
          </span>
        </header>
        <div className="act-columns">
          {STATUS_ORDER.map((status) => {
            const items = board?.columns[status] || [];
            return (
              <div className={`act-column col-${status}`} key={status}>
                <div className="act-column-head">
                  <span>{board?.labels[status] || status}</span>
                  <b>{items.length}</b>
                </div>
                {items.map((item) => (
                  <button
                    key={item.id}
                    className={`act-card ${selected?.id === item.id ? 'active' : ''}`}
                    onClick={() => setSelected(item)}
                  >
                    <span className={`act-sev ${item.severity}`}>{SEVERITY_TEXT[item.severity]}</span>
                    <strong>{item.title}</strong>
                    <small>
                      {item.owner ? `责任人 ${item.owner}` : '未指派'}
                      {item.due_date ? ` · 截止 ${item.due_date}` : ''}
                      {item.overdue ? ' · 已逾期' : ''}
                    </small>
                    {item.verify && (
                      <em className={`act-verify ${item.verify.disposition}`}>
                        {item.verify.disposition_label}
                      </em>
                    )}
                  </button>
                ))}
                {items.length === 0 && <div className="act-column-empty">暂无</div>}
              </div>
            );
          })}
        </div>
      </section>

      <section className="act-maint">
        <header>
          <h2>
            <Wrench size={15} /> 设备维保时间轴
          </h2>
          <span>把校准/维修事件记进来，判断良率拐点是不是设备原因时就有据可查。</span>
        </header>
        <MaintenancePanel
          datasetId={datasetId}
          equipment={dataset?.equipment || []}
          events={events}
          canManage={canManage}
          onChanged={load}
          onError={onError}
        />
      </section>

      {selected && detail && (
        <ActionDetail
          item={detail}
          onClose={() => setSelected(null)}
          onPatch={patch}
          onVerify={runVerify}
          onLogAdded={(item) => {
            setDetail(item);
            void load();
          }}
          onError={onError}
        />
      )}
    </div>
  );
}

function ShieldAlertIcon() {
  return <ShieldCheck size={18} />;
}

function ActionDetail({
  item,
  onClose,
  onPatch,
  onVerify,
  onLogAdded,
  onError,
}: {
  item: ActionItem;
  onClose: () => void;
  onPatch: (payload: Record<string, unknown>) => Promise<void>;
  onVerify: () => Promise<void>;
  onLogAdded: (item: ActionItem) => void;
  onError: (message: string) => void;
}) {
  const [form, setForm] = useState({
    owner: item.owner || '',
    due_date: item.due_date || '',
    root_cause: item.root_cause || '',
    containment: item.containment || '',
    corrective: item.corrective || '',
  });
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setForm({
      owner: item.owner || '',
      due_date: item.due_date || '',
      root_cause: item.root_cause || '',
      containment: item.containment || '',
      corrective: item.corrective || '',
    });
  }, [item]);

  const next = NEXT_STATUS[item.status];

  return (
    <aside className="act-detail">
      <header>
        <div>
          <span className={`act-sev ${item.severity}`}>{SEVERITY_TEXT[item.severity]}</span>
          <h2>{item.title}</h2>
        </div>
        <button className="act-close" onClick={onClose} aria-label="关闭">
          <X size={16} />
        </button>
      </header>

      <div className="act-detail-body">
        {item.detail && <p className="act-detail-text">{item.detail}</p>}

        <div className="act-facts">
          <div>
            <span>建单时水平</span>
            <b>{percent(item.baseline?.yield ?? null)}</b>
            <small>
              {item.baseline?.window
                ? `${item.baseline.window.start} ~ ${item.baseline.window.end}`
                : '建单时的数据'}
            </small>
          </div>
          <div>
            <span>复验结果</span>
            <b>{item.verify ? percent(item.verify.current_yield) : '未复验'}</b>
            <small>
              {item.verify
                ? `${item.verify.disposition_label}${
                    item.verify.significant ? ' · 变化可信' : ' · 还在波动范围内'
                  }`
                : '到期后点「立即复验」'}
            </small>
          </div>
          <div>
            <span>当前状态</span>
            <b>{item.status_label}</b>
            <small>
              {item.dimension && item.group_value
                ? `${DIMENSION_LABEL[item.dimension] || '范围'}：${item.group_value}`
                : '整个产品'}
            </small>
          </div>
        </div>

        <div className="act-form">
          <label>
            责任人
            <input
              value={form.owner}
              placeholder="谁负责这单"
              onChange={(event) => setForm({ ...form, owner: event.target.value })}
              onBlur={() => onPatch({ owner: form.owner })}
            />
          </label>
          <label>
            截止日期
            <input
              type="date"
              value={form.due_date}
              onChange={(event) => setForm({ ...form, due_date: event.target.value })}
              onBlur={() => onPatch({ due_date: form.due_date })}
            />
          </label>
          <label className="span-2">
            原因分析
            <textarea
              rows={2}
              value={form.root_cause}
              placeholder="5Why 结论：为什么会发生、为什么没被发现"
              onChange={(event) => setForm({ ...form, root_cause: event.target.value })}
              onBlur={() => onPatch({ root_cause: form.root_cause })}
            />
          </label>
          <label className="span-2">
            临时遏制措施
            <textarea
              rows={2}
              value={form.containment}
              placeholder="先把不良拦住：全检、隔离、停线…"
              onChange={(event) => setForm({ ...form, containment: event.target.value })}
              onBlur={() => onPatch({ containment: form.containment })}
            />
          </label>
          <label className="span-2">
            长期纠正措施
            <textarea
              rows={2}
              value={form.corrective}
              placeholder="改什么（工装/参数/检验标准），由谁在什么时间完成"
              onChange={(event) => setForm({ ...form, corrective: event.target.value })}
              onBlur={() => onPatch({ corrective: form.corrective })}
            />
          </label>
        </div>

        <div className="act-buttons">
          {next && (
            <button
              className="primary"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                await onPatch({ status: next.to });
                setBusy(false);
              }}
            >
              <Hammer size={14} /> {next.label}
            </button>
          )}
          <button
            className="ghost"
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              await onVerify();
              setBusy(false);
            }}
          >
            <RefreshCw size={14} /> 立即复验
          </button>
        </div>

        <div className="act-timeline">
          <h3>
            <CalendarClock size={14} /> 处理记录
          </h3>
          <ul>
            {(item.logs || []).map((log) => (
              <li key={log.id}>
                <time>{log.at}</time>
                <span>{log.text}</span>
                <em>{log.author}</em>
              </li>
            ))}
          </ul>
          <div className="act-log-add">
            <input
              value={note}
              placeholder="补一条进展，例如「已更换夹具，待观察 3 天」"
              onChange={(event) => setNote(event.target.value)}
            />
            <button
              disabled={!note.trim()}
              onClick={async () => {
                try {
                  const updated = await api.addActionLog(item.id, note.trim());
                  setNote('');
                  onLogAdded(updated);
                } catch (error) {
                  onError((error as Error).message);
                }
              }}
            >
              <Plus size={13} /> 添加
            </button>
          </div>
        </div>
      </div>
    </aside>
  );
}

function MaintenancePanel({
  datasetId,
  equipment,
  events,
  canManage,
  onChanged,
  onError,
}: {
  datasetId: string;
  equipment: string[];
  events: MaintenanceEvent[];
  canManage: boolean;
  onChanged: () => Promise<void>;
  onError: (message: string) => void;
}) {
  const [form, setForm] = useState({
    equipment_id: '',
    event_date: new Date().toISOString().slice(0, 10),
    kind: KINDS[0],
    note: '',
  });

  useEffect(() => {
    if (!form.equipment_id && equipment.length) {
      setForm((prev) => ({ ...prev, equipment_id: equipment[0] }));
    }
  }, [equipment, form.equipment_id]);

  const submit = async () => {
    try {
      await api.addMaintenance(datasetId, form);
      setForm({ ...form, note: '' });
      await onChanged();
    } catch (error) {
      onError((error as Error).message);
    }
  };

  return (
    <div className="act-maint-body">
      <div className="act-maint-form">
        <select
          value={form.equipment_id}
          onChange={(event) => setForm({ ...form, equipment_id: event.target.value })}
        >
          {equipment.map((item) => (
            <option key={item} value={item}>
              {item}
            </option>
          ))}
        </select>
        <input
          type="date"
          value={form.event_date}
          onChange={(event) => setForm({ ...form, event_date: event.target.value })}
        />
        <select
          value={form.kind}
          onChange={(event) => setForm({ ...form, kind: event.target.value })}
        >
          {KINDS.map((item) => (
            <option key={item} value={item}>
              {item}
            </option>
          ))}
        </select>
        <input
          placeholder="备注：换了什么、谁做的"
          value={form.note}
          onChange={(event) => setForm({ ...form, note: event.target.value })}
        />
        <button onClick={submit} disabled={!form.equipment_id || !form.event_date}>
          <Plus size={13} /> 记录
        </button>
      </div>
      {events.length === 0 ? (
        <div className="act-column-empty">还没有维保记录。</div>
      ) : (
        <ul className="act-maint-list">
          {events.map((event) => (
            <li key={event.id}>
              <b>{event.event_date}</b>
              <span>{event.equipment_id}</span>
              <em>{event.kind}</em>
              <small>{event.note}</small>
              <button
                className="act-del"
                disabled={!canManage}
                title={canManage ? '删除这条维保记录' : '当前账号不能删除维保记录'}
                onClick={async () => {
                  await api.deleteMaintenance(event.id);
                  await onChanged();
                }}
                aria-label="删除"
              >
                <Trash2 size={13} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
