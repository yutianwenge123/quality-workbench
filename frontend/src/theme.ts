export type ThemeMode = 'standard' | 'day' | 'night' | 'custom';
export type BgKind = 'aurora' | 'nebula' | 'image';
export type Tone = 'dark' | 'light';

export interface ThemeState {
  mode: ThemeMode;
  bg: BgKind;
  image: string | null;
  tone: Tone;
  blur: number;
  dim: number;
}

export const THEME_KEY = 'quality-theme-v1';
/** 背景图片单独存放：避免每次切换模式都序列化几 MB 的 base64 */
export const THEME_IMAGE_KEY = 'quality-theme-bg';

export const MODE_LABEL: Record<ThemeMode, string> = {
  standard: '标准模式',
  day: '日间模式',
  night: '夜间模式',
  custom: '自定义背景',
};

export const MODE_HINT: Record<ThemeMode, string> = {
  standard: '深空蓝紫 · 默认',
  day: '明亮清爽 · 白天',
  night: '纯黑低扰 · 深夜',
  custom: '背景可换 · 个性',
};

export const DEFAULT_THEME: ThemeState = {
  mode: 'standard',
  bg: 'aurora',
  image: null,
  tone: 'dark',
  blur: 8,
  dim: 12,
};

const MODES: ThemeMode[] = ['standard', 'day', 'night', 'custom'];
const BGS: BgKind[] = ['aurora', 'nebula', 'image'];

function clamp(n: number, min: number, max: number, fallback: number) {
  if (typeof n !== 'number' || Number.isNaN(n)) return fallback;
  return Math.min(max, Math.max(min, n));
}

function isDataImage(v: unknown): v is string {
  return typeof v === 'string' && v.startsWith('data:');
}

export function normalizeTheme(raw: unknown): ThemeState {
  const p = (raw || {}) as Partial<ThemeState>;
  const mode = MODES.includes(p.mode as ThemeMode)
    ? (p.mode as ThemeMode)
    : DEFAULT_THEME.mode;
  const bg = BGS.includes(p.bg as BgKind) ? (p.bg as BgKind) : DEFAULT_THEME.bg;
  return {
    mode,
    bg,
    image: isDataImage(p.image) ? p.image : null,
    tone: p.tone === 'light' ? 'light' : 'dark',
    blur: Math.round(clamp(p.blur as number, 0, 24, DEFAULT_THEME.blur)),
    dim: Math.round(clamp(p.dim as number, 0, 70, DEFAULT_THEME.dim)),
  };
}

export function loadTheme(): ThemeState {
  let cfg: Partial<ThemeState> = {};
  let legacyImage: string | null = null;
  try {
    const raw = localStorage.getItem(THEME_KEY);
    if (raw) cfg = JSON.parse(raw) as Partial<ThemeState>;
    if (isDataImage(cfg.image)) legacyImage = cfg.image;
  } catch {
    cfg = {};
  }
  // 分享链接可临时指定主题（?theme=day / night / standard），不写回本地偏好：
  // 投屏、打印、截图时不用先教对方去哪里切换。
  const override = new URLSearchParams(location.search).get('theme');
  if (override && (MODES as string[]).includes(override)) {
    cfg = { ...cfg, mode: override as ThemeMode };
  }
  // 旧版本把图片塞在 THEME_KEY 里，这里迁移到独立 key
  let image = legacyImage;
  try {
    const stored = localStorage.getItem(THEME_IMAGE_KEY);
    if (isDataImage(stored)) {
      image = stored;
    } else if (legacyImage) {
      localStorage.setItem(THEME_IMAGE_KEY, legacyImage);
    }
  } catch {
    /* 配额不足时退回内存态 */
  }
  return normalizeTheme({ ...cfg, image });
}

/** 上次写入的图片，用来跳过重复的大字符串写入 */
let lastSavedImage: string | null | undefined;

export function saveTheme(state: ThemeState) {
  try {
    localStorage.setItem(
      THEME_KEY,
      JSON.stringify({
        mode: state.mode,
        bg: state.bg,
        tone: state.tone,
        blur: state.blur,
        dim: state.dim,
      }),
    );
  } catch {
    /* 隐私模式或配额不足时忽略 */
  }
  if (state.image === lastSavedImage) return;
  try {
    if (state.image) localStorage.setItem(THEME_IMAGE_KEY, state.image);
    else localStorage.removeItem(THEME_IMAGE_KEY);
    lastSavedImage = state.image;
  } catch {
    /* 图片过大写不进时，本次会话仍然生效 */
  }
}

/* ---------- 写 <html> 上时缓存上次的值，避免重复触发全局样式重算 ---------- */
let applied: {
  theme?: string;
  bg?: string;
  tone?: string;
  blur?: string;
  dim?: string;
  image?: string;
} = {};

export function applyTheme(state: ThemeState) {
  const root = document.documentElement;
  const custom = state.mode === 'custom';
  const bg = custom ? state.bg : 'none';
  const tone: Tone = custom && state.bg === 'image' ? state.tone : 'dark';

  if (applied.theme !== state.mode) {
    root.dataset.theme = state.mode;
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) {
      meta.setAttribute('content', state.mode === 'day' ? '#eef1f7' : '#0a0f1c');
    }
    applied.theme = state.mode;
  }
  if (applied.bg !== bg) {
    root.dataset.bg = bg;
    applied.bg = bg;
  }
  if (applied.tone !== tone) {
    root.dataset.bgTone = tone;
    applied.tone = tone;
  }

  const image = custom && state.bg === 'image' && state.image ? state.image : '';
  if (applied.image !== image) {
    if (image) root.style.setProperty('--bg-image', `url("${image}")`);
    else root.style.removeProperty('--bg-image');
    applied.image = image;
  }

  const blur = custom ? `${state.blur}px` : state.mode === 'standard' ? '14px' : '0px';
  if (applied.blur !== blur) {
    root.style.setProperty('--bg-blur', blur);
    applied.blur = blur;
  }
  const dim = String(custom ? state.dim / 100 : 0);
  if (applied.dim !== dim) {
    root.style.setProperty('--bg-dim', dim);
    applied.dim = dim;
  }
}

/** 拖动滑块时直接改 CSS 变量用的轻量写入，绕过 React 与存储 */
export function previewVar(key: 'blur' | 'dim', value: number) {
  const root = document.documentElement;
  if (key === 'blur') {
    root.style.setProperty('--bg-blur', `${value}px`);
    applied.blur = `${value}px`;
  } else {
    const dim = String(value / 100);
    root.style.setProperty('--bg-dim', dim);
    applied.dim = dim;
  }
}

/** 拖动期间临时关闭滤镜过渡，避免过渡队列堆积导致卡顿 */
export function setDragging(on: boolean) {
  const root = document.documentElement;
  if (on) root.setAttribute('data-bg-drag', '1');
  else root.removeAttribute('data-bg-drag');
}

/** 切换瞬间：暂停背景动画、缩短过渡 */
let switchTimer = 0;
export function markSwitching() {
  const root = document.documentElement;
  root.setAttribute('data-theme-anim', '1');
  window.clearTimeout(switchTimer);
  switchTimer = window.setTimeout(() => {
    root.removeAttribute('data-theme-anim');
  }, 360);
}

function nextFrame() {
  return new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
}

/** 读取本地图片：等比压到 1600px 内、转 JPEG，并按平均亮度选深/浅玻璃 */
export async function readBackgroundFile(
  file: File,
): Promise<{ image: string; tone: Tone }> {
  if (!file.type.startsWith('image/')) {
    throw new Error('请选择图片文件（JPG / PNG / WebP）');
  }
  if (file.size > 24 * 1024 * 1024) {
    throw new Error('图片超过 24MB，请先压缩后再上传');
  }

  // 先让出两帧，把"处理中"渲染出来，避免按钮看起来点了没反应
  await nextFrame();

  let source: CanvasImageSource;
  let naturalW: number;
  let naturalH: number;
  let bitmap: ImageBitmap | null = null;
  try {
    bitmap = await createImageBitmap(file);
    source = bitmap;
    naturalW = bitmap.width;
    naturalH = bitmap.height;
  } catch {
    const dataUrl = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result));
      reader.onerror = () => reject(new Error('图片读取失败，请换一张试试'));
      reader.readAsDataURL(file);
    });
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = () => reject(new Error('图片读取失败，请换一张试试'));
      el.src = dataUrl;
    });
    source = img;
    naturalW = img.width;
    naturalH = img.height;
  }

  const max = 1600;
  const scale = Math.min(1, max / Math.max(naturalW, naturalH));
  const width = Math.max(1, Math.round(naturalW * scale));
  const height = Math.max(1, Math.round(naturalH * scale));

  // 亮度取样直接在 40x40 的小画布上做，成本可忽略
  let avg = 90;
  const probe = document.createElement('canvas');
  probe.width = 40;
  probe.height = 40;
  const pctx = probe.getContext('2d', { willReadFrequently: true });
  if (pctx) {
    pctx.drawImage(source, 0, 0, 40, 40);
    const { data } = pctx.getImageData(0, 0, 40, 40);
    let sum = 0;
    for (let i = 0; i < data.length; i += 4) {
      sum += 0.2126 * data[i] + 0.7152 * data[i + 1] + 0.0722 * data[i + 2];
    }
    avg = sum / (data.length / 4);
  }

  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext('2d');
  if (!ctx) {
    if (bitmap) bitmap.close();
    throw new Error('当前浏览器不支持图片处理，请换用 Chrome / Edge');
  }
  ctx.drawImage(source, 0, 0, width, height);
  if (bitmap) bitmap.close();

  // 编码前再让一帧，让"处理中"保持响应
  await nextFrame();
  const image = canvas.toDataURL('image/jpeg', 0.82);
  return { image, tone: avg > 150 ? 'light' : 'dark' };
}
