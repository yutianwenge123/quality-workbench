import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  LoaderCircle,
  Mail,
  MessageSquare,
  ShieldCheck,
  Smartphone,
  X,
} from 'lucide-react';
import {
  normalizePhone,
  sendCode,
  verifyCode,
  startWechatLogin,
  type CloudUser,
} from '../cloud';

type Props = {
  open: boolean;
  onClose: () => void;
  onSignedIn: (user: CloudUser) => void;
};

type Channel = 'phone' | 'email';
type Challenge = Awaited<ReturnType<typeof sendCode>>;

export default function AuthPanel({ open, onClose, onSignedIn }: Props) {
  const [channel, setChannel] = useState<Channel>('phone');
  const [account, setAccount] = useState('');
  const [code, setCode] = useState('');
  const [challenge, setChallenge] = useState<Challenge | null>(null);
  const [sending, setSending] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [countdown, setCountdown] = useState(0);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const timer = useRef<number>(0);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  useEffect(() => {
    window.clearInterval(timer.current);
    if (countdown <= 0) return;
    timer.current = window.setInterval(() => {
      setCountdown((v) => (v <= 1 ? 0 : v - 1));
    }, 1000);
    return () => window.clearInterval(timer.current);
  }, [countdown]);

  useEffect(() => {
    if (!open) {
      setAccount('');
      setCode('');
      setChallenge(null);
      setError('');
      setNotice('');
      setCountdown(0);
    }
  }, [open]);

  if (!open) return null;

  const reset = (next: Channel) => {
    setChannel(next);
    setAccount('');
    setCode('');
    setChallenge(null);
    setError('');
    setNotice('');
    setCountdown(0);
  };

  const target = () => {
    if (channel === 'phone') {
      return { phone: normalizePhone(account) };
    }
    const value = account.trim();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) {
      throw new Error('请填写正确的邮箱地址');
    }
    return { email: value };
  };

  const requestCode = async () => {
    setError('');
    setNotice('');
    setSending(true);
    try {
      const started = await sendCode(target());
      setChallenge(started);
      setCountdown(60);
      setNotice(
        channel === 'phone'
          ? '验证码已发送，请查看手机短信'
          : '验证码已发送，请查看邮箱（含垃圾邮件箱）',
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSending(false);
    }
  };

  const submit = async () => {
    if (!challenge) {
      setError('请先获取验证码');
      return;
    }
    if (!code.trim()) {
      setError('请输入验证码');
      return;
    }
    setError('');
    setVerifying(true);
    try {
      const user = await verifyCode(challenge, code);
      onSignedIn(user);
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setVerifying(false);
    }
  };

  const wechat = async () => {
    setError('');
    try {
      await startWechatLogin();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <div className="modal-mask" role="dialog" aria-modal="true" aria-label="登录">
      <div className="modal-card auth-card">
        <div className="modal-head">
          <h2>登录质析</h2>
          <button onClick={onClose} aria-label="关闭">
            <X size={16} />
          </button>
        </div>
        <p className="modal-sub">
          登录后，每次分析的结论会自动存到云端，换台设备也能翻回来看；
          不登录一样可以做分析，只是不留记录。
        </p>

        <div className="auth-tabs">
          <button
            className={channel === 'phone' ? 'active' : ''}
            onClick={() => reset('phone')}
          >
            <Smartphone size={14} />
            手机号登录
          </button>
          <button
            className={channel === 'email' ? 'active' : ''}
            onClick={() => reset('email')}
          >
            <Mail size={14} />
            邮箱登录
          </button>
        </div>

        <label className="auth-field">
          <span>{channel === 'phone' ? '手机号' : '邮箱地址'}</span>
          <input
            value={account}
            onChange={(e) => {
              setAccount(e.target.value);
              setChallenge(null);
              setCode('');
              setCountdown(0);
              setNotice('');
            }}
            placeholder={
              channel === 'phone' ? '13800001111' : 'you@example.com'
            }
            inputMode={channel === 'phone' ? 'tel' : 'email'}
            autoComplete={channel === 'phone' ? 'tel' : 'email'}
          />
        </label>

        <label className="auth-field">
          <span>验证码</span>
          <div className="auth-code-row">
            <input
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="6 位数字"
              inputMode="numeric"
              maxLength={8}
              onKeyDown={(e) => {
                if (e.key === 'Enter') submit();
              }}
            />
            <button
              type="button"
              className="auth-code-button"
              onClick={requestCode}
              disabled={sending || countdown > 0 || !account.trim()}
            >
              {sending ? (
                <LoaderCircle size={13} className="spin" />
              ) : countdown > 0 ? (
                `${countdown}s 后重发`
              ) : challenge ? (
                '重新发送'
              ) : (
                '获取验证码'
              )}
            </button>
          </div>
        </label>

        {notice && !error && (
          <div className="auth-hint ok">
            <CheckCircle2 size={13} />
            {notice}
          </div>
        )}
        {error && (
          <div className="auth-hint error">
            <AlertTriangle size={13} />
            {error}
          </div>
        )}

        <button
          className="auth-submit"
          onClick={submit}
          disabled={verifying || !challenge}
        >
          {verifying ? (
            <>
              <LoaderCircle size={15} className="spin" /> 正在登录…
            </>
          ) : (
            '登录 / 注册'
          )}
        </button>

        <div className="auth-divider">
          <span>或</span>
        </div>

        <button className="auth-wechat" onClick={wechat}>
          <MessageSquare size={15} />
          微信扫码登录
        </button>
        <p className="auth-foot">
          <ShieldCheck size={12} />
          手机号与邮箱仅用于登录，不会进入分析数据，也不会发给模型。
        </p>
      </div>
    </div>
  );
}
