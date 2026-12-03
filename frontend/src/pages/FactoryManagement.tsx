import { useEffect, useState } from 'react';
import {
  Factory,
  Plus,
  Trash2,
  Pencil,
  Sparkles,
  CheckCircle2,
  LoaderCircle,
  Layers,
  Bot,
  X,
  Building2,
  DatabaseZap,
} from 'lucide-react';
import type { Factory as FactoryType, FactoryTree } from '../types';
import { api, formatNumber } from '../api';

const emptyFactory = (): FactoryType => ({
  factory_name: '',
  factory_address: '',
  production_line_list: [
    {
      line_name: '',
      line_type: '',
      work_station_list: [
        {
          station_name: '',
          device_list: [
            {
              device_name: '',
              device_model: '',
              device_id: '',
              device_brand: '',
              process_list: [
                {
                  process_name: '',
                  process_desc: '',
                  inspect_items: [],
                  normal_threshold: {},
                },
              ],
            },
          ],
        },
      ],
    },
  ],
});

function addProcess(device: FactoryType['production_line_list'][number]['work_station_list'][number]['device_list'][number]) {
  device.process_list.push({
    process_name: '',
    process_desc: '',
    inspect_items: [],
    normal_threshold: {},
  });
}
function addDevice(station: FactoryType['production_line_list'][number]['work_station_list'][number]) {
  station.device_list.push({
    device_name: '',
    device_model: '',
    device_id: '',
    device_brand: '',
    process_list: [{ process_name: '', process_desc: '', inspect_items: [], normal_threshold: {} }],
  });
}
function addStation(line: FactoryType['production_line_list'][number]) {
  line.work_station_list.push({ station_name: '', device_list: [] });
}
function addLine(factory: FactoryType) {
  factory.production_line_list.push({ line_name: '', line_type: '', work_station_list: [] });
}

/** AI 解析结果的结构化预览：把 JSON 树翻译成人能读的「厂房→产线→工位→设备→工序」清单。 */
function TreePreview({ tree }: { tree: FactoryTree }) {
  let lineCount = 0;
  let deviceCount = 0;
  let processCount = 0;
  tree.factory_list.forEach((f) => {
    f.production_line_list.forEach((l) => {
      lineCount += 1;
      l.work_station_list.forEach((s) => {
        s.device_list.forEach((d) => {
          deviceCount += 1;
          processCount += d.process_list.length;
        });
      });
    });
  });
  return (
    <div className="tree-preview">
      <div className="tree-summary">
        共识别 <b>{tree.factory_list.length}</b> 个厂房、<b>{lineCount}</b> 条产线、<b>{deviceCount}</b> 台设备、
        <b>{processCount}</b> 道工序：
      </div>
      {tree.factory_list.map((f, fi) => (
        <div className="tree-node" key={fi} style={{ borderLeft: '3px solid var(--accent, #136b5f)', paddingLeft: 10 }}>
          <div>
            <b>{f.factory_name || '（未命名厂房）'}</b>
            {f.factory_address ? <span className="subtle"> · {f.factory_address}</span> : null}
          </div>
          {f.production_line_list.map((l, li) => (
            <div key={li} style={{ margin: '6px 0 0 10px' }}>
              <div>
                🏭 产线：<b>{l.line_name || '（未命名）'}</b>
                {l.line_type ? <span className="subtle">（{l.line_type}）</span> : null}
              </div>
              {l.work_station_list.map((s, si) => (
                <div key={si} style={{ margin: '4px 0 0 14px' }}>
                  <span className="subtle">工位 · {s.station_name || '（未命名）'}</span>
                  {s.device_list.map((d, di) => (
                    <div key={di} style={{ margin: '3px 0 0 14px' }}>
                      🔧 {d.device_name || '（未命名设备）'}
                      {d.device_model ? <span className="subtle"> · 型号 {d.device_model}</span> : null}
                      {d.device_brand ? <span className="subtle"> · {d.device_brand}</span> : null}
                      <div style={{ margin: '2px 0 0 14px' }}>
                        {d.process_list.length ? (
                          d.process_list.map((p, pi) => (
                            <span key={pi} className="tag small" style={{ marginRight: 6 }}>
                              工序：{p.process_name || '（未命名）'}
                            </span>
                          ))
                        ) : (
                          <span className="subtle">（该设备暂无工序）</span>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              ))}
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

export default function FactoryManagement({ onError }: { onError: (m: string) => void }) {
  const [factories, setFactories] = useState<FactoryType[]>([]);
  const [draft, setDraft] = useState<FactoryType>(emptyFactory());
  const [editingId, setEditingId] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const [aiText, setAiText] = useState('');
  const [aiPreview, setAiPreview] = useState<FactoryTree | null>(null);
  const [aiParsing, setAiParsing] = useState(false);
  const [notice, setNotice] = useState('');
  const [generating, setGenerating] = useState<string | null>(null);

  const refresh = () => {
    api.factoryList().then(setFactories).catch((e) => onError(e.message));
  };
  useEffect(refresh, []);

  const save = async () => {
    setLoading(true);
    setNotice('');
    try {
      if (editingId) {
        await api.factoryUpdate(editingId, draft);
        setNotice('已保存修改。');
      } else {
        await api.factoryManualAdd({ factory_list: [draft] });
        setNotice('已录入厂房数据。');
      }
      setDraft(emptyFactory());
      setEditingId(null);
      refresh();
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  const startEdit = (f: FactoryType) => {
    setDraft(JSON.parse(JSON.stringify(f)));
    setEditingId(f.id || null);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };
  const remove = async (id: string) => {
    if (!window.confirm('确认删除该厂房及其全部数据？此操作不可撤销。')) return;
    try {
      await api.factoryDelete(id);
      setNotice('已删除。');
      refresh();
    } catch (e) {
      onError((e as Error).message);
    }
  };

  const doParse = async () => {
    if (!aiText.trim()) return;
    setAiParsing(true);
    setAiPreview(null);
    setNotice('');
    try {
      const tree = await api.factoryAiParse(aiText.trim());
      setAiPreview(tree);
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setAiParsing(false);
    }
  };
  const confirmAi = async () => {
    if (!aiPreview) return;
    setAiParsing(true);
    try {
      const res = await api.factoryAiParseAdd(aiText.trim(), aiPreview);
      setNotice(`AI 解析结果已入库，共 ${res.created} 个厂房。`);
      setAiPreview(null);
      setAiText('');
      refresh();
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setAiParsing(false);
    }
  };

  const buildDataset = async (f: FactoryType) => {
    if (!f.id) return;
    setGenerating(f.id);
    setNotice('');
    try {
      const r = await api.factoryDataset(f.id);
      setNotice(
        `已生成检测数据集「${r.dataset.name}」：${formatNumber(r.dataset.event_count)} 条检测记录，` +
          `工序 ${Object.keys(r.mapping.operations).join('/')}、设备 ${Object.keys(r.mapping.equipment).join('/')}。` +
          '可到「AI 分析工作台」的「用哪份数据」里选「用我的台账数据」，然后在数据集下拉中选择它。',
      );
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setGenerating(null);
    }
  };

  return (
    <div className="factory-page">
      <div className="page-title-row">
        <div>
          <div className="eyebrow">车间档案</div>
          <h1>
            产线与设备<span className="tag">先把家底建起来</span>
          </h1>
          <p>
            把车间有哪些厂房、产线、工位、设备、工序录进来。可以手动填，也可以把一段车间描述粘进去，让 AI 帮你拆。
          </p>
        </div>
      </div>
      <div className="data-relation-note">
        <strong>这里建的是车间的「家底」，不是每天的检测记录。</strong>
        填好厂房 → 产线 → 工位 → 设备 → 工序，系统才知道每条检测记录该算到哪台设备、哪道工序头上，
        「E2 设备偏低」这种结论才成立。检测记录本身在「数据接入」里导入。
        <br />
        还没有检测数据？在厂房卡片上点「按产线生成台账」，系统会按这套结构生成一份可直接分析的台账，
        工序与设备一一对应；之后导入正式台账，分析口径完全一样。
      </div>
      {notice && (
        <div className="notice">
          <CheckCircle2 size={16} />
          {notice}
          <button onClick={() => setNotice('')}>关闭</button>
        </div>
      )}
      <div className="factory-columns">
        <div className="factory-left">
          <section className="surface">
            <div className="section-line">
              <h3>
                <Pencil size={15} />
                {editingId ? '编辑厂房' : '手动录入厂房'}
              </h3>
              <FactoryForm draft={draft} setDraft={setDraft} />
              <div className="factory-actions">
                {editingId && (
                  <button
                    className="secondary"
                    onClick={() => {
                      setDraft(emptyFactory());
                      setEditingId(null);
                    }}
                  >
                    取消编辑
                  </button>
                )}
                <button className="primary" onClick={save} disabled={loading}>
                  {loading ? <LoaderCircle size={15} className="spin" /> : <Plus size={15} />}
                  {editingId ? '保存修改' : '保存入库'}
                </button>
              </div>
            </div>
          </section>

          <section className="surface">
            <div className="section-line">
              <h3>
                <Bot size={15} />
                AI 自动录入
              </h3>
            </div>
            <p className="subtle" style={{ marginBottom: 8 }}>
              直接描述你的厂房、流水线、设备、工序，AI 会自动帮你拆成结构化档案。
            </p>
            <textarea
              className="ai-textarea"
              value={aiText}
              onChange={(e) => setAiText(e.target.value)}
              placeholder="例如：我们的一号生产车间在东莞，有一条组装A线，包含上料工位和检测工位。上料工位有一台型号为 XT-200 的冲压机，品牌三菱，工序是冲压成型，检测项有尺寸和外观，标准阈值是 ±0.5mm；检测工位有一台海克斯康三坐标测量仪……"
              maxLength={8000}
            />
            <div className="factory-actions">
              <button className="primary" onClick={doParse} disabled={aiParsing || !aiText.trim()}>
                {aiParsing ? <LoaderCircle size={15} className="spin" /> : <Sparkles size={15} />}
                AI 解析并预览
              </button>
            </div>
            {aiPreview && (
              <div className="ai-preview">
                <div className="section-line">
                  <h4>解析结果预览（请确认无误后再入库）</h4>
                  <span className="tag small">待确认</span>
                </div>
                <TreePreview tree={aiPreview} />
                {aiPreview.additional_note ? (
                  <p className="subtle" style={{ marginTop: 6 }}>补充说明：{aiPreview.additional_note}</p>
                ) : null}
                <div className="factory-actions">
                  <button className="primary" onClick={confirmAi} disabled={aiParsing}>
                    <CheckCircle2 size={15} />
                    确认并入库
                  </button>
                  <button className="secondary" onClick={() => setAiPreview(null)}>
                    <X size={15} />
                    放弃
                  </button>
                </div>
              </div>
            )}
          </section>
        </div>

        <aside className="factory-list">
          <div className="section-line">
            <h3>
              <Building2 size={15} />
              已录入厂房（{factories.length}）
            </h3>
          </div>
          {factories.length ? (
            factories.map((f) => (
              <div className="factory-card" key={f.id}>
                <div className="factory-card-head">
                  <strong>{f.factory_name || '（未命名）'}</strong>
                  <div className="button-group">
                    <button
                      className="text-button factory-generate"
                      title="按这套产线结构生成一份检测台账，工序与设备自动对应"
                      disabled={generating === f.id}
                      onClick={() => buildDataset(f)}
                    >
                      {generating === f.id ? (
                        <LoaderCircle size={13} className="spin" />
                      ) : (
                        <DatabaseZap size={13} />
                      )}
                      按产线生成台账
                    </button>
                    <button className="icon-button" title="编辑" onClick={() => startEdit(f)}>
                      <Pencil size={14} />
                    </button>
                    <button className="icon-button danger" title="删除" onClick={() => remove(f.id!)}>
                      <Trash2 size={14} />
                    </button>
                  </div>
                </div>
                {f.factory_address && <small>位置：{f.factory_address}</small>}
                <div className="factory-meta">
                  <span>
                    <Layers size={12} /> {f.production_line_list.length} 条产线
                  </span>
                  <span>
                    工位{' '}
                    {f.production_line_list.reduce(
                      (a, l) => a + l.work_station_list.length,
                      0,
                    )}
                  </span>
                  <span>
                    设备{' '}
                    {f.production_line_list.reduce(
                      (a, l) =>
                        a +
                        l.work_station_list.reduce(
                          (b, s) => b + s.device_list.length,
                          0,
                        ),
                      0,
                    )}
                  </span>
                </div>
                {f.production_line_list.map((l, idx) => (
                  <div className="factory-line-chip" key={idx}>
                    {l.line_name || '（未命名产线）'}
                    {l.line_type ? ` · ${l.line_type}` : ''}
                  </div>
                ))}
              </div>
            ))
          ) : (
            <div className="empty-small">暂无录入数据。可手动录入，或用 AI 自动录入。</div>
          )}
        </aside>
      </div>
    </div>
  );
}

function FactoryForm({
  draft,
  setDraft,
}: {
  draft: FactoryType;
  setDraft: (f: FactoryType) => void;
}) {
  const set = (fn: (f: FactoryType) => void) => {
    const next = JSON.parse(JSON.stringify(draft));
    fn(next);
    setDraft(next);
  };
  return (
    <div className="factory-form">
      <div className="form-grid">
        <label>
          厂房名称
          <input
            value={draft.factory_name || ''}
            onChange={(e) => set((f) => (f.factory_name = e.target.value))}
            placeholder="例如：一号生产车间"
          />
        </label>
        <label>
          厂房位置
          <input
            value={draft.factory_address || ''}
            onChange={(e) => set((f) => (f.factory_address = e.target.value))}
            placeholder="例如：东莞厂区"
          />
        </label>
      </div>
      {draft.production_line_list.map((line, li) => (
        <div className="factory-block" key={li}>
          <div className="block-head">
            <span>产线 {li + 1}</span>
            <button className="text-button" onClick={() => set((f) => f.production_line_list.splice(li, 1))}>
              <Trash2 size={13} /> 删除
            </button>
          </div>
          <div className="form-grid">
            <label>
              流水线名称
              <input value={line.line_name || ''} onChange={(e) => set((f) => (f.production_line_list[li].line_name = e.target.value))} />
            </label>
            <label>
              产线类型
              <input value={line.line_type || ''} onChange={(e) => set((f) => (f.production_line_list[li].line_type = e.target.value))} placeholder="组装/冲压/注塑…" />
            </label>
          </div>
          {line.work_station_list.map((station, si) => (
            <div className="factory-block sub" key={si}>
              <div className="block-head">
                <span>工位 {si + 1}</span>
                <button className="text-button" onClick={() => set((f) => f.production_line_list[li].work_station_list.splice(si, 1))}>
                  <Trash2 size={13} /> 删除
                </button>
              </div>
              <label>
                工位名称
                <input value={station.station_name || ''} onChange={(e) => set((f) => (f.production_line_list[li].work_station_list[si].station_name = e.target.value))} />
              </label>
              {station.device_list.map((device, di) => (
                <div className="factory-block sub sub2" key={di}>
                  <div className="block-head">
                    <span>设备 {di + 1}</span>
                    <button className="text-button" onClick={() => set((f) => f.production_line_list[li].work_station_list[si].device_list.splice(di, 1))}>
                      <Trash2 size={13} /> 删除
                    </button>
                  </div>
                  <div className="form-grid">
                    <label>设备名称
                      <input value={device.device_name || ''} onChange={(e) => set((f) => (f.production_line_list[li].work_station_list[si].device_list[di].device_name = e.target.value))} />
                    </label>
                    <label>设备型号
                      <input value={device.device_model || ''} onChange={(e) => set((f) => (f.production_line_list[li].work_station_list[si].device_list[di].device_model = e.target.value))} />
                    </label>
                    <label>设备编号
                      <input value={device.device_id || ''} onChange={(e) => set((f) => (f.production_line_list[li].work_station_list[si].device_list[di].device_id = e.target.value))} />
                    </label>
                    <label>设备品牌
                      <input value={device.device_brand || ''} onChange={(e) => set((f) => (f.production_line_list[li].work_station_list[si].device_list[di].device_brand = e.target.value))} />
                    </label>
                  </div>
                  {device.process_list.map((proc, pi) => (
                    <div className="factory-block sub2" key={pi}>
                      <div className="block-head">
                        <span>工序 {pi + 1}</span>
                        <button className="text-button" onClick={() => set((f) => f.production_line_list[li].work_station_list[si].device_list[di].process_list.splice(pi, 1))}>
                          <Trash2 size={13} /> 删除
                        </button>
                      </div>
                      <div className="form-grid">
                        <label>工序名称
                          <input value={proc.process_name || ''} onChange={(e) => set((f) => (f.production_line_list[li].work_station_list[si].device_list[di].process_list[pi].process_name = e.target.value))} />
                        </label>
                        <label>工序描述
                          <input value={proc.process_desc || ''} onChange={(e) => set((f) => (f.production_line_list[li].work_station_list[si].device_list[di].process_list[pi].process_desc = e.target.value))} />
                        </label>
                      </div>
                      <label>这道工序检查哪些项目
                        <input
                          value={proc.inspect_items.join('、')}
                          onChange={(e) =>
                            set(
                              (f) =>
                                (f.production_line_list[li].work_station_list[si].device_list[di].process_list[pi].inspect_items = e.target.value
                                  .split(/[,，、]/)
                                  .map((s) => s.trim())
                                  .filter(Boolean)),
                            )
                          }
                          placeholder="尺寸、外观、重量"
                        />
                      </label>
                      <label>
                        合格标准（写「项目 标准」，用逗号隔开）
                        <input
                          value={Object.entries(proc.normal_threshold || {})
                            .map(([key, value]) => (value ? `${key} ${value}` : key))
                            .join('，')}
                          placeholder="尺寸 ±0.5mm，外观 无划伤"
                          onChange={(e) => {
                            // 用户在界面上写的是「尺寸 ±0.5mm」，内部仍存成结构化对象；
                            // 让人直接填 JSON 是把开发者的麻烦转嫁给车间。
                            const parsed: Record<string, string> = {};
                            e.target.value
                              .split(/[,，;；]/)
                              .map((part) => part.trim())
                              .filter(Boolean)
                              .forEach((part) => {
                                const match = part.match(/^(.+?)[\s:：=]+(.+)$/);
                                if (match) parsed[match[1].trim()] = match[2].trim();
                                else parsed[part] = '';
                              });
                            set(
                              (f) =>
                                (f.production_line_list[li].work_station_list[si].device_list[di].process_list[pi].normal_threshold = parsed),
                            );
                          }}
                        />
                      </label>
                    </div>
                  ))}
                  <button className="add-line-btn" onClick={() => set((f) => addProcess(f.production_line_list[li].work_station_list[si].device_list[di]))}>
                    <Plus size={13} /> 添加工序
                  </button>
                </div>
              ))}
              <button className="add-line-btn" onClick={() => set((f) => addDevice(f.production_line_list[li].work_station_list[si]))}>
                <Plus size={13} /> 添加设备
              </button>
            </div>
          ))}
          <button className="add-line-btn" onClick={() => set((f) => addStation(f.production_line_list[li]))}>
            <Plus size={13} /> 添加工位
          </button>
        </div>
      ))}
      <button className="add-line-btn" onClick={() => set((f) => addLine(f))}>
        <Plus size={13} /> 添加流水线
      </button>
    </div>
  );
}
