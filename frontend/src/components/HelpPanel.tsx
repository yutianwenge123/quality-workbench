import { useEffect } from 'react';
import {
  BookOpen,
  Database,
  Keyboard,
  LifeBuoy,
  ShieldCheck,
  Sparkles,
  X,
} from 'lucide-react';
import type { System } from '../types';

type Props = {
  open: boolean;
  onClose: () => void;
  system: System | null;
  loggedIn: boolean;
  onOpenLogin: () => void;
  onOpenModel: () => void;
};

const SHORTCUTS: Array<[string, string]> = [
  ['Enter', '在问题框里发送分析请求'],
  ['Shift + Enter', '换行，不发送'],
  ['Esc', '关闭当前弹层'],
];

/** 术语表：这些都是行业里常用的说法，但不同厂叫法不一样，集中解释一次，省得边看边猜。 */
const GLOSSARY: Array<[string, string]> = [
  ['一次通过率', '第一次检测就合格的件数，占首次检测总件数的比例。返修后才合格的不算。'],
  ['直通率', '一件产品走完全部工序、全程不返工的估计概率。按件逐一核对的叫「首轮直通率」，口径更严。'],
  ['个百分点', '两个百分比相减的单位。从 95% 降到 90%，是降了 5 个百分点。'],
  ['质量雷达', '系统按固定规则扫出来的异常清单，按严重程度排序，点开能看到支撑数字。'],
  ['逃逸 / 漏判', '前道判合格、后道判不合格＝逃逸；前道判不合格、后道判合格＝漏判（多为误判或返修后放行）。'],
  ['控制图', '把每天的不合格率画成线，中间是平时水平，虚线是正常波动范围。跑出虚线，说明有特殊原因。'],
  ['质量损失', '把报废和返工按单件成本折算成钱，只算能从检测数据推出来的部分。'],
  ['建单 / 复验', '把异常变成有责任人的任务；到期用同一口径再算一次，确认真的改善才关单。'],
];

export default function HelpPanel({
  open,
  onClose,
  system,
  loggedIn,
  onOpenLogin,
  onOpenModel,
}: Props) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="modal-mask" role="dialog" aria-modal="true" aria-label="帮助">
      <div className="modal-card help-card">
        <div className="modal-head">
          <h2>四步走完一次质量闭环</h2>
          <button onClick={onClose} aria-label="关闭">
            <X size={16} />
          </button>
        </div>

        <ol className="help-steps">
          <li>
            <span>1</span>
            <div>
              <strong>看驾驶舱</strong>
              <p>首屏一句话已经写明：现在多少、比上期怎么样、谁在拖后腿。</p>
            </div>
          </li>
          <li>
            <span>2</span>
            <div>
              <strong>问一句</strong>
              <p>
                问「近一周一次通过率为什么下降」，系统会逐层查到工序和设备；
                也可以从驾驶舱点「让 AI 查到底」直接带问题过去。
              </p>
            </div>
          </li>
          <li>
            <span>3</span>
            <div>
              <strong>建单整改</strong>
              <p>确认是问题就建单，定人和截止日。建单时会把当时的水平一起存下来。</p>
            </div>
          </li>
          <li>
            <span>4</span>
            <div>
              <strong>到期复验</strong>
              <p>到期再算一次，用同一口径对比。数据确实好转才关单，避免白改一场。</p>
            </div>
          </li>
        </ol>

        <div className="help-grid">
          <section>
            <h3>
              <Keyboard size={14} /> 键盘操作
            </h3>
            <dl className="help-keys">
              {SHORTCUTS.map(([key, desc]) => (
                <div key={key}>
                  <dt>
                    <kbd>{key}</kbd>
                  </dt>
                  <dd>{desc}</dd>
                </div>
              ))}
            </dl>
          </section>

          <section>
            <h3>
              <Database size={14} /> 当前数据与模型
            </h3>
            <ul className="help-facts">
              <li>
                <span>系统版本</span>
                <strong>v{system?.version || '—'}</strong>
              </li>
              <li>
                <span>分析参考日</span>
                <strong>{system?.reference_date || '—'}</strong>
              </li>
              <li>
                <span>当前模型</span>
                <strong>
                  {system?.preset_name || system?.model || '未配置'}
                  {system?.provider === 'ollama' ? '（本地）' : '（云端）'}
                </strong>
              </li>
            </ul>
            <button className="link-button" onClick={onOpenModel}>
              打开模型设置
            </button>
          </section>
        </div>

        <div className="help-faq">
          <h3>
            <LifeBuoy size={14} /> 术语速查
          </h3>
          <dl className="help-glossary">
            {GLOSSARY.map(([term, explain]) => (
              <div key={term}>
                <dt>{term}</dt>
                <dd>{explain}</dd>
              </div>
            ))}
          </dl>
        </div>

        <div className="help-faq">
          <h3>
            <LifeBuoy size={14} /> 常见问题
          </h3>
          <details>
            <summary>分析结果里说「模型连不上」怎么办？</summary>
            <p>
              这时系统已经按固定规则把这一轮算完了，数字结论依然可靠，只是少了 AI 的措辞和追问。
              到「模型设置」里换一个能用的模型（云端填一次密钥），或按提示装一个本机模型即可。
            </p>
          </details>
          <details>
            <summary>「不可比」是什么意思？</summary>
            <p>
              指上一段同样长的周期里没有检测记录，只能给出这一期的数值，没法判断是升还是降。
              把分析周期往前挪，或先导入上一周期的数据。
            </p>
          </details>
          <details>
            <summary>为什么有的下降没有进质量雷达？</summary>
            <p>
              雷达只报「差距明确、样本也够」的信号。样本太少时只显示差值，不下结论，
              避免「4 件坏 1 件＝下降 25%」这种误报。
            </p>
          </details>
          <details>
            <summary>为什么一定要登录？数据会混在一起吗？</summary>
            <p>
              不登录进不去。你导入的台账、出的分析、建的整改单都记在自己账号下，
              换个人登录看到的是空工作台，互相看不到。
            </p>
          </details>
        </div>

        <div className="help-foot">
          <span>
            <ShieldCheck size={12} /> 台账只归你的账号，别人看不到
          </span>
          {loggedIn ? (
            <span className="help-account">
              <Sparkles size={12} /> 已登录，数据记在本账号下
            </span>
          ) : (
            <button className="link-button" onClick={onOpenLogin}>
              <BookOpen size={12} /> 登录后数据才归到你的账号
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
