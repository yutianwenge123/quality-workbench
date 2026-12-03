import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Palette,
  Sun,
  Moon,
  Sparkles,
  ImagePlus,
  Check,
  X,
  ChevronDown,
  RotateCcw,
} from 'lucide-react';
import {
  applyTheme,
  DEFAULT_THEME,
  loadTheme,
  markSwitching,
  MODE_HINT,
  MODE_LABEL,
  normalizeTheme,
  previewVar,
  readBackgroundFile,
  saveTheme,
  setDragging,
  type BgKind,
  type ThemeMode,
  type ThemeState,
} from '../theme';

const MODES: ThemeMode[] = ['standard', 'day', 'night', 'custom'];

const MODE_ICON: Record<ThemeMode, typeof Palette> = {
  standard: Sparkles,
  day: Sun,
  night: Moon,
  custom: Palette,
};

const BUILT_IN: { id: Exclude<BgKind, 'image'>; name: string; desc: string }[] =
  [
    { id: 'aurora', name: '极光穹顶', desc: '流动极光' },
    { id: 'nebula', name: '星轨矩阵', desc: '深空星轨' },
  ];

interface Props {
  onError?: (message: string) => void;
}

export default function ThemeSwitcher({ onError }: Props) {
  const [state, setState] = useState<ThemeState>(() => loadTheme());
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  /** 滑块拖动中的即时值：只驱动数字显示与 CSS 变量，不进全局 state */
  const [live, setLive] = useState(() => ({
    blur: state.blur,
    dim: state.dim,
  }));
  const liveRef = useRef(live);
  const rafRef = useRef(0);
  const pendingVar = useRef<{ blur?: number; dim?: number }>({});
  const saveTimer = useRef(0);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);

  // 立即应用外观；存储写入防抖，避免连续操作时反复序列化
  useEffect(() => {
    applyTheme(state);
    window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => saveTheme(state), 220);
    return () => window.clearTimeout(saveTimer.current);
  }, [state]);

  // 外部重置时同步滑块显示
  useEffect(() => {
    liveRef.current = { blur: state.blur, dim: state.dim };
    setLive(liveRef.current);
  }, [state.blur, state.dim]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (!wrapRef.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  useEffect(
    () => () => {
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
      setDragging(false);
    },
    [],
  );

  const update = useCallback((patch: Partial<ThemeState>) => {
    if (
      patch.mode !== undefined ||
      patch.bg !== undefined ||
      patch.image !== undefined
    ) {
      markSwitching();
    }
    // 外部改动了数值（如"重置背景"）时，同步滑块的即时值
    if (patch.blur !== undefined || patch.dim !== undefined) {
      liveRef.current = {
        blur: patch.blur ?? liveRef.current.blur,
        dim: patch.dim ?? liveRef.current.dim,
      };
      setLive(liveRef.current);
      setDragging(false);
    }
    setState((prev) => normalizeTheme({ ...prev, ...patch }));
  }, []);

  const flushVar = useCallback(() => {
    rafRef.current = 0;
    const p = pendingVar.current;
    if (p.blur !== undefined) previewVar('blur', p.blur);
    if (p.dim !== undefined) previewVar('dim', p.dim);
    pendingVar.current = {};
  }, []);

  /** 拖动中：一帧只写一次 CSS 变量，不触发 React 全局重算 */
  const dragVar = useCallback(
    (key: 'blur' | 'dim', value: number) => {
      pendingVar.current[key] = value;
      if (!rafRef.current) rafRef.current = requestAnimationFrame(flushVar);
    },
    [flushVar],
  );

  const commitSliders = useCallback(() => {
    if (rafRef.current) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = 0;
    }
    pendingVar.current = {};
    setDragging(false);
    // 以 liveRef 为准：rAF 可能已经把缓冲区刷空，用缓冲判断会漏提交
    const { blur, dim } = liveRef.current;
    previewVar('blur', blur);
    previewVar('dim', dim);
    setState((prev) =>
      prev.blur === blur && prev.dim === dim
        ? prev
        : normalizeTheme({ ...prev, blur, dim }),
    );
  }, []);

  const onRange = (key: 'blur' | 'dim', raw: string) => {
    const value = Number(raw);
    if (Number.isNaN(value)) return;
    liveRef.current = { ...liveRef.current, [key]: value };
    setLive(liveRef.current);
    dragVar(key, value);
  };

  const pickMode = (mode: ThemeMode) => {
    if (mode === 'custom' && !state.image) {
      update({ mode, bg: state.bg === 'image' ? 'aurora' : state.bg });
      return;
    }
    update({ mode });
  };

  const onFile = async (file?: File | null) => {
    if (!file) return;
    setBusy(true);
    try {
      const { image, tone } = await readBackgroundFile(file);
      update({ mode: 'custom', bg: 'image', image, tone, dim: 34 });
    } catch (e) {
      onError?.((e as Error).message);
    } finally {
      setBusy(false);
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  const Icon = MODE_ICON[state.mode];
  const activeBg = useMemo(
    () => (state.bg === 'image' ? state.image : state.bg),
    [state.bg, state.image],
  );
  const dragging = () => setDragging(true);

  return (
    <div className="theme-switcher" ref={wrapRef}>
      <button
        className={`theme-trigger ${open ? 'open' : ''}`}
        onClick={() => setOpen((v) => !v)}
        title="切换界面风格"
        aria-haspopup="dialog"
        aria-expanded={open}
      >
        <Icon size={15} />
        <span>{MODE_LABEL[state.mode].replace('模式', '')}</span>
        <ChevronDown size={13} className={open ? 'flip' : ''} />
      </button>

      {open && (
        <div className="theme-pop" role="dialog" aria-label="界面风格">
          <div className="theme-pop-head">
            <div>
              <strong>界面风格</strong>
              <small>三套模式 + 自定义背景，随时切换</small>
            </div>
            <button
              className="icon-button"
              aria-label="关闭"
              onClick={() => setOpen(false)}
            >
              <X size={15} />
            </button>
          </div>

          <div className="theme-grid">
            {MODES.map((m) => {
              const ModeIcon = MODE_ICON[m];
              return (
                <button
                  key={m}
                  className={`theme-tile ${m === state.mode ? 'active' : ''}`}
                  onClick={() => pickMode(m)}
                  aria-pressed={m === state.mode}
                >
                  <span className={`theme-preview pv-${m}`}>
                    {m === 'custom' && activeBg ? (
                      <span
                        className={`pv-bg pv-bg-${state.bg}`}
                        style={
                          state.bg === 'image' && state.image
                            ? { backgroundImage: `url(${state.image})` }
                            : undefined
                        }
                      />
                    ) : null}
                    <i className="pv-rail" />
                    <i className="pv-card pv-a" />
                    <i className="pv-card pv-b" />
                  </span>
                  <span className="theme-tile-name">
                    <ModeIcon size={12} />
                    {MODE_LABEL[m]}
                    {m === state.mode && <Check size={12} className="pv-check" />}
                  </span>
                  <small>{MODE_HINT[m]}</small>
                </button>
              );
            })}
          </div>

          {state.mode === 'custom' && (
            <div className="bg-panel">
              <div className="bg-panel-title">
                自定义背景
                <span>内置两款，也可上传本地图片</span>
              </div>
              <div className="bg-thumbs">
                {BUILT_IN.map((b) => (
                  <button
                    key={b.id}
                    className={`bg-thumb ${state.bg === b.id ? 'active' : ''}`}
                    onClick={() => update({ bg: b.id })}
                  >
                    <span className={`bg-thumb-art thumb-${b.id}`} />
                    <b>{b.name}</b>
                    <em>{b.desc}</em>
                  </button>
                ))}
                <button
                  className={`bg-thumb ${state.bg === 'image' ? 'active' : ''}`}
                  onClick={() => fileRef.current?.click()}
                  disabled={busy}
                >
                  {state.image ? (
                    <span
                      className="bg-thumb-art thumb-upload"
                      style={{ backgroundImage: `url(${state.image})` }}
                    />
                  ) : (
                    <span className="bg-thumb-art thumb-empty">
                      <ImagePlus size={18} />
                    </span>
                  )}
                  <b>{busy ? '处理中…' : '本地上传'}</b>
                  <em>{state.image ? '已使用' : 'JPG/PNG'}</em>
                </button>
              </div>
              <input
                ref={fileRef}
                type="file"
                accept="image/*"
                hidden
                onChange={(e) => onFile(e.target.files?.[0])}
              />

              <div className="theme-sliders">
                <label>
                  <span>模糊</span>
                  <input
                    type="range"
                    min={0}
                    max={24}
                    step={1}
                    value={live.blur}
                    onPointerDown={dragging}
                    onPointerUp={commitSliders}
                    onPointerCancel={commitSliders}
                    onKeyUp={commitSliders}
                    onBlur={commitSliders}
                    onChange={(e) => onRange('blur', e.target.value)}
                  />
                  <em>{live.blur}px</em>
                </label>
                <label>
                  <span>暗化</span>
                  <input
                    type="range"
                    min={0}
                    max={70}
                    step={1}
                    value={live.dim}
                    onPointerDown={dragging}
                    onPointerUp={commitSliders}
                    onPointerCancel={commitSliders}
                    onKeyUp={commitSliders}
                    onBlur={commitSliders}
                    onChange={(e) => onRange('dim', e.target.value)}
                  />
                  <em>{live.dim}%</em>
                </label>
              </div>

              <div className="theme-pop-foot">
                <span>
                  {state.bg === 'image' && state.tone === 'light'
                    ? '已按亮图自动匹配浅色玻璃'
                    : '深色背景配深色玻璃'}
                </span>
                <button
                  className="text-button"
                  onClick={() =>
                    update({
                      bg: 'aurora',
                      image: null,
                      tone: 'dark',
                      blur: DEFAULT_THEME.blur,
                      dim: DEFAULT_THEME.dim,
                    })
                  }
                >
                  <RotateCcw size={12} />
                  重置背景
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
