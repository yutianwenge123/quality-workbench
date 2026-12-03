import { Component, type ErrorInfo, type ReactNode } from 'react';

type Props = { children: ReactNode };
type State = { error: Error | null };

/**
 * 兜底错误边界：任何页面组件抛异常时不再整页白屏，
 * 而是给出可恢复的提示（刷新 / 清空本地缓存重进）。
 */
export default class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    // 保留到控制台，方便现场排查
    console.error('[质析] 页面渲染异常：', error, info.componentStack);
  }

  private reload = () => {
    location.reload();
  };

  private reset = () => {
    try {
      localStorage.removeItem('quality-session');
      localStorage.removeItem('quality-theme-bg');
    } catch {
      /* 隐私模式下不可写，忽略 */
    }
    this.setState({ error: null });
    location.hash = 'workbench';
    location.reload();
  };

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="crash-screen" role="alert">
        <div className="crash-card">
          <div className="eyebrow">可以恢复的错误</div>
          <h1>这个页面加载时出了点问题</h1>
          <p>
            分析数据本身不会丢失，会话与结果都保存在本地数据库里。
            可以先刷新重试；如果仍然打不开，再清空本地界面缓存。
          </p>
          <details className="crash-detail">
            <summary>技术细节（可截图发给 IT 同事）</summary>
            <pre>{this.state.error.message}</pre>
          </details>
          <div className="crash-actions">
            <button className="primary" onClick={this.reload}>
              刷新页面
            </button>
            <button className="secondary" onClick={this.reset}>
              清空界面缓存并重进
            </button>
          </div>
        </div>
      </div>
    );
  }
}
