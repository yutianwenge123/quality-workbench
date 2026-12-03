import { useEffect, useRef, useState } from 'react';
import { LogOut, ShieldCheck, UserRound } from 'lucide-react';
import type { LocalUser } from '../auth';

type Props = {
  user: LocalUser;
  onSignOut: () => void;
};

/** 顶栏账号：显示当前登录人，退出后回到登录页。 */
export default function LocalAccount({ user, onSignOut }: Props) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener('mousedown', onClick);
    return () => window.removeEventListener('mousedown', onClick);
  }, [open]);

  const name = user.display_name || user.username;
  const initial = (name[0] || '用').toUpperCase();
  const admin = user.role === 'root';

  return (
    <div className="account" ref={box}>
      <button
        className={`account-button ${open ? 'open' : ''}`}
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        title={`${name}（${user.username}）`}
      >
        <span className="account-initial">{initial}</span>
      </button>
      {open && (
        <div className="account-menu">
          <div className="account-head">
            <strong>
              {name}
              {admin && <span className="role-tag root">系统管理员</span>}
            </strong>
            <small>账号 {user.username}</small>
          </div>
          {admin && (
            <div className="account-note">
              <ShieldCheck size={12} />
              可改模型配置、删除记录、管理账号
            </div>
          )}
          <button
            className="danger"
            onClick={() => {
              setOpen(false);
              onSignOut();
            }}
          >
            <LogOut size={14} />
            退出登录
          </button>
          <div className="account-foot">
            <UserRound size={12} />
            换账号登录会看到另一个人的数据
          </div>
        </div>
      )}
    </div>
  );
}
