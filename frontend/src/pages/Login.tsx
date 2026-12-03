import { useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Database,
  LoaderCircle,
  LockKeyhole,
  ShieldCheck,
  UserRound,
} from 'lucide-react';
import { login, register, type LocalUser } from '../auth';

type Props = {
  onSignedIn: (user: LocalUser) => void;
};

/**
 * 登录门面：没登录就进不来。
 * 一个账号一份数据目录，所以这里强调「登录的是你自己的账号，看到的是你自己的数据」。
 */
export default function Login({ onSignedIn }: Props) {
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const submit = async () => {
    if (busy) return;
    setError('');
    if (!username.trim()) {
      setError('请填写账号');
      return;
    }
    if (password.length < 6) {
      setError('密码至少 6 位');
      return;
    }
    setBusy(true);
    try {
      const user =
        mode === 'login'
          ? await login(username.trim(), password)
          : await register(username.trim(), password, displayName.trim());
      onSignedIn(user);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="gate">
      <div className="gate-art" aria-hidden="true">
        <div className="gate-glow" />
        <div className="gate-grid" />
      </div>

      <div className="gate-inner">
        <section className="gate-pitch">
          <div className="gate-brand">
            <span className="gate-mark">质</span>
            <div>
              <strong>质析 · 质量分析工作台</strong>
              <small>用一句话，把台账变成结论</small>
            </div>
          </div>
          <h1>
            登录你自己的账号，
            <br />
            看到你自己的车间数据。
          </h1>
          <ul className="gate-points">
            <li>
              <LockKeyhole size={15} />
              <div>
                <strong>先登录，再使用</strong>
                <span>未登录时任何分析接口都不接受请求，数据不会裸奔。</span>
              </div>
            </li>
            <li>
              <Database size={15} />
              <div>
                <strong>一人一份数据</strong>
                <span>
                  每个账号独立的数据库与快照文件，别人导入的台账在你这里看不到。
                </span>
              </div>
            </li>
            <li>
              <UserRound size={15} />
              <div>
                <strong>换账号就是换工作台</strong>
                <span>同一个账号下次登录，之前导入的台账和分析记录都还在。</span>
              </div>
            </li>
            <li>
              <ShieldCheck size={15} />
              <div>
                <strong>结论能翻回原始记录</strong>
                <span>每条结论都带着依据，点开就能看到是哪批、哪台设备、哪天的问题。</span>
              </div>
            </li>
          </ul>
          <p className="gate-note">整套系统也可以装在自己的电脑上，断网照样能用。</p>
        </section>

        <section className="gate-card">
          <div className="auth-tabs">
            <button
              className={mode === 'login' ? 'active' : ''}
              onClick={() => {
                setMode('login');
                setError('');
              }}
            >
              登录
            </button>
            <button
              className={mode === 'register' ? 'active' : ''}
              onClick={() => {
                setMode('register');
                setError('');
              }}
            >
              注册新账号
            </button>
          </div>

          <label className="auth-field">
            <span>账号</span>
            <input
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="例如 zhang.gong"
              autoComplete="username"
              onKeyDown={(e) => {
                if (e.key === 'Enter') submit();
              }}
            />
          </label>

          {mode === 'register' && (
            <label className="auth-field">
              <span>显示名（可不填）</span>
              <input
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="例如 张工"
                onKeyDown={(e) => {
                  if (e.key === 'Enter') submit();
                }}
              />
            </label>
          )}

          <label className="auth-field">
            <span>密码</span>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={mode === 'register' ? '至少 6 位' : '输入密码'}
              autoComplete={mode === 'register' ? 'new-password' : 'current-password'}
              onKeyDown={(e) => {
                if (e.key === 'Enter') submit();
              }}
            />
          </label>

          {error ? (
            <div className="auth-hint error">
              <AlertTriangle size={13} />
              {error}
            </div>
          ) : mode === 'register' ? (
            <div className="auth-hint ok">
              <CheckCircle2 size={13} />
              新账号是干净的：登录后先从「数据接入」导入自己的台账。
            </div>
          ) : (
            <div className="auth-hint">
              <span className="gate-users">第一次使用请先注册；已有账号直接登录。</span>
            </div>
          )}

          <button className="auth-submit" onClick={submit} disabled={busy}>
            {busy ? <LoaderCircle size={14} className="spin" /> : <ArrowRight size={14} />}
            {mode === 'login' ? '登录并进入工作台' : '创建账号并进入'}
          </button>
        </section>
      </div>
    </div>
  );
}
