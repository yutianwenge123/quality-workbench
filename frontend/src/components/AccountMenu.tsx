import { useEffect, useRef, useState } from 'react';
import {
  ClipboardList,
  LoaderCircle,
  LogIn,
  LogOut,
  Trash2,
  X,
} from 'lucide-react';
import {
  deleteRecord,
  displayName,
  listRecords,
  maskAccount,
  type AnalysisRecord,
  type CloudUser,
} from '../cloud';

type Props = {
  user: CloudUser | null;
  onOpenLogin: () => void;
  onSignOut: () => void;
  onAsk: (question: string) => void;
  onError: (message: string) => void;
  /** 分析完成时递增，用来提示记录列表刷新 */
  refreshKey: number;
};

export default function AccountMenu({
  user,
  onOpenLogin,
  onSignOut,
  onAsk,
  onError,
  refreshKey,
}: Props) {
  const [open, setOpen] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const [records, setRecords] = useState<AnalysisRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener('mousedown', onClick);
    return () => window.removeEventListener('mousedown', onClick);
  }, [open]);

  useEffect(() => {
    if (!drawer || !user) return;
    let alive = true;
    setLoading(true);
    listRecords()
      .then((rows) => {
        if (alive) setRecords(rows);
      })
      .catch((e) => onError((e as Error).message))
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [drawer, user, refreshKey, onError]);

  if (!user) {
    return (
      <button className="login-entry" onClick={onOpenLogin}>
        <LogIn size={14} />
        登录
      </button>
    );
  }

  const initial = (displayName(user)[0] || '用').toUpperCase();

  return (
    <>
      <div className="account" ref={box}>
        <button
          className={`account-button ${open ? 'open' : ''}`}
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          title={displayName(user)}
        >
          {user.avatarUrl ? (
            <img src={user.avatarUrl} alt="" />
          ) : (
            <span className="account-initial">{initial}</span>
          )}
        </button>
        {open && (
          <div className="account-menu">
            <div className="account-head">
              <strong>{displayName(user)}</strong>
              <small>{maskAccount(user)}</small>
            </div>
            <button
              onClick={() => {
                setOpen(false);
                setDrawer(true);
              }}
            >
              <ClipboardList size={14} />
              我的分析记录
            </button>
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
          </div>
        )}
      </div>

      {drawer && (
        <div className="modal-mask" role="dialog" aria-modal="true">
          <div className="modal-card record-card">
            <div className="modal-head">
              <h2>我的分析记录</h2>
              <button onClick={() => setDrawer(false)} aria-label="关闭">
                <X size={16} />
              </button>
            </div>
            <p className="modal-sub">
              存在云端，只有你自己的账号能看到。点任意一条可以把这个问题重新问一遍。
            </p>
            {loading ? (
              <div className="record-empty">
                <LoaderCircle size={16} className="spin" /> 正在读取…
              </div>
            ) : records.length === 0 ? (
              <div className="record-empty">
                还没有记录。做一次分析后，结论会自动存到这里。
              </div>
            ) : (
              <ul className="record-list">
                {records.map((row) => (
                  <li key={row.id}>
                    <button
                      className="record-main"
                      onClick={() => {
                        onAsk(row.question);
                        setDrawer(false);
                      }}
                    >
                      <strong>{row.question}</strong>
                      <span>{row.conclusion || '（无结论摘要）'}</span>
                      <small>
                        {new Date(row.created_at).toLocaleString('zh-CN', {
                          month: '2-digit',
                          day: '2-digit',
                          hour: '2-digit',
                          minute: '2-digit',
                        })}
                        {row.dataset_name ? ` · ${row.dataset_name}` : ''}
                        {row.product_id ? ` · 产品 ${row.product_id}` : ''}
                      </small>
                    </button>
                    <button
                      className="record-del"
                      aria-label="删除这条记录"
                      onClick={async () => {
                        try {
                          await deleteRecord(row.id);
                          setRecords((prev) => prev.filter((x) => x.id !== row.id));
                        } catch (e) {
                          onError((e as Error).message);
                        }
                      }}
                    >
                      <Trash2 size={13} />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </>
  );
}
