import { useEffect } from 'react';
import {
  ArrowRight,
  Gauge,
  ShieldCheck,
  Sparkles,
  UploadCloud,
  X,
} from 'lucide-react';

type Page = 'overview' | 'workbench' | 'actions' | 'import';

type Step = {
  page: Page;
  title: string;
  body: string;
  action: string;
  icon: React.ReactNode;
  meta: string;
};

const STEPS: Step[] = [
  {
    page: 'overview',
    title: '先看现在的质量状况',
    body: '一屏给出一次通过率、谁在拖后腿、从哪天开始不对。不用翻报表，进来就知道今天该管什么。',
    action: '打开驾驶舱',
    icon: <Gauge size={17} />,
    meta: '约 40 秒',
  },
  {
    page: 'workbench',
    title: '问一句，让系统查到设备',
    body: '点「让 AI 查到底」，它会先把范围收到工序，再收到设备，每一步都附上数字依据，不是一句空话。',
    action: '去提问',
    icon: <Sparkles size={17} />,
    meta: '约 60 秒',
  },
  {
    page: 'actions',
    title: '把结论变成有人负责的事',
    body: '一键建单，自动带上建单时的水平；定责任人、定截止日，看板上一眼知道卡在哪一步。',
    action: '去建单',
    icon: <ShieldCheck size={17} />,
    meta: '约 40 秒',
  },
  {
    page: 'actions',
    title: '到期复验，数据说好才算好',
    body: '到期重算一次，和建单时的水平对比。真的改善了才允许关单，避免「改了但没效果」也算完成。',
    action: '看复验',
    icon: <ShieldCheck size={17} />,
    meta: '约 40 秒',
  },
  {
    page: 'import',
    title: '换成你自己的台账',
    body: 'Excel、CSV 拖进来就行，列名不用改。系统会逐行检查，指出哪一行有问题。',
    action: '去导入',
    icon: <UploadCloud size={17} />,
    meta: '约 30 秒',
  },
];

export default function TourPanel({
  open,
  onClose,
  onGo,
}: {
  open: boolean;
  onClose: () => void;
  onGo: (page: Page) => void;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="modal-mask" role="dialog" aria-modal="true" aria-label="系统导览">
      <div className="modal-card tour-card">
        <div className="modal-head tour-head">
          <div>
            <span className="tour-flag">第一次用 · 建议先看这里</span>
            <h2>3 分钟，走完一次质量闭环</h2>
            <p className="tour-sub">
              从「发现异常」到「确认关闭」，五步看完。每一步都能直接点进去试。
            </p>
          </div>
          <button onClick={onClose} aria-label="关闭">
            <X size={16} />
          </button>
        </div>

        <ol className="tour-steps">
          {STEPS.map((step, index) => (
            <li key={step.title}>
              <span className="tour-index">{index + 1}</span>
              <div className="tour-body">
                <div className="tour-title">
                  <i>{step.icon}</i>
                  <strong>{step.title}</strong>
                </div>
                <p>{step.body}</p>
              </div>
              <em className="tour-meta">{step.meta}</em>
              <button className="tour-go" onClick={() => onGo(step.page)}>
                {step.action}
                <ArrowRight size={13} />
              </button>
            </li>
          ))}
        </ol>

        <div className="tour-foot">
          <span>换个数据集不用重新学，分析方式完全一样。</span>
          <button className="tour-skip" onClick={onClose}>
            先自己看看
          </button>
        </div>
      </div>
    </div>
  );
}
