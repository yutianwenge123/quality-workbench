import { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  LoaderCircle,
  RefreshCw,
  ShieldCheck,
  Trash2,
  UserRound,
} from 'lucide-react';
import { api, dateLabel, formatNumber } from '../api';
import type { AdminUser } from '../types';

type Props = {
  meId: string;
  onError: (message: string) => void;
};

/**
 * 账号与权限：只有管理员能进来。
 * 这一页能改角色、能删账号，所以按钮后面都有一次明确的二次确认。
 */
export default function Admin({ meId, onError }: Props) {
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [notice, setNotice] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.adminUsers();
      setUsers(data.users);
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, [onError]);

  useEffect(() => {
    void load();
  }, [load]);

  const changeRole = async (user: AdminUser, role: 'root' | 'user') => {
    const label = role === 'root' ? '设为管理员' : '收回管理员权限';
    if (!window.confirm(`确定对「${user.display_name || user.username}」执行「${label}」吗？`))
      return;
    setBusy(user.id);
    try {
      await api.setUserRole(user.id, role);
      setNotice(`已${label}：${user.display_name || user.username}`);
      await load();
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setBusy('');
    }
  };

  const remove = async (user: AdminUser) => {
    const name = user.display_name || user.username;
    if (
      !window.confirm(
        `删除账号「${name}」会同时删掉它导入的全部台账与分析记录，且无法恢复。确定继续吗？`,
      )
    )
      return;
    setBusy(user.id);
    try {
      await api.deleteUser(user.id);
      setNotice(`已删除账号：${name}`);
      await load();
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setBusy('');
    }
  };

  const rootCount = users.filter((u) => u.role === 'root').length;

  return (
    <div className="data-page">
      <div className="page-title-row">
        <div>
          <div className="eyebrow">系统管理</div>
          <h1>
            账号与权限<span className="tag">仅管理员可见</span>
          </h1>
          <p>
            每个账号的数据各自独立存放，这里只调整「谁有管理权限」，看不到也动不了别人的台账内容。
          </p>
        </div>
        <div className="button-group">
          <button className="secondary" onClick={() => void load()} disabled={loading}>
            <RefreshCw size={15} />
            刷新
          </button>
        </div>
      </div>

      <div className="admin-roles">
        <div className="admin-role-card">
          <span className="admin-role-icon root">
            <ShieldCheck size={16} />
          </span>
          <div>
            <strong>管理员（root）</strong>
            <p>全部权限：导入分析之外，还能改模型配置、删除分析记录与保养记录、关闭告警、管理账号。</p>
          </div>
        </div>
        <div className="admin-role-card">
          <span className="admin-role-icon">
            <UserRound size={16} />
          </span>
          <div>
            <strong>普通用户</strong>
            <p>
              只做业务：看数据、导台账、跑分析、写整改单。改配置、删记录这类风险操作会被后端直接拒绝（403）。
            </p>
          </div>
        </div>
      </div>

      {notice && <div className="admin-notice">{notice}</div>}

      {loading ? (
        <div className="panel-empty">
          <LoaderCircle size={18} className="spin" />
        </div>
      ) : (
        <div className="admin-table-wrap">
          <table className="admin-table">
            <thead>
              <tr>
                <th>账号</th>
                <th>姓名</th>
                <th>角色</th>
                <th>数据</th>
                <th>创建时间</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {users.map((u) => {
                const self = u.id === meId;
                const lastRoot = u.role === 'root' && rootCount <= 1;
                return (
                  <tr key={u.id} className={self ? 'self' : ''}>
                    <td>
                      <strong>{u.username}</strong>
                      {self && <span className="admin-self-tag">当前登录</span>}
                    </td>
                    <td>{u.display_name || '—'}</td>
                    <td>
                      <span className={`role-tag ${u.role === 'root' ? 'root' : ''}`}>
                        {u.role === 'root' ? '管理员' : '普通用户'}
                      </span>
                    </td>
                    <td className="muted">{u.has_data ? '已有台账' : '空'}</td>
                    <td className="muted">{dateLabel(u.created_at)}</td>
                    <td>
                      <div className="admin-actions">
                        <button
                          className="link-button"
                          disabled={busy === u.id || self || lastRoot}
                          title={
                            self
                              ? '不能改自己的角色'
                              : lastRoot
                                ? '系统至少保留一个管理员'
                                : ''
                          }
                          onClick={() => void changeRole(u, u.role === 'root' ? 'user' : 'root')}
                        >
                          {busy === u.id ? (
                            <LoaderCircle size={13} className="spin" />
                          ) : u.role === 'root' ? (
                            '降为普通用户'
                          ) : (
                            '设为管理员'
                          )}
                        </button>
                        <button
                          className="link-button danger"
                          disabled={busy === u.id || self || lastRoot}
                          title={self ? '不能删除当前登录的账号' : lastRoot ? '系统至少保留一个管理员' : ''}
                          onClick={() => void remove(u)}
                        >
                          <Trash2 size={13} />
                          删除
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="admin-foot">
            <AlertTriangle size={13} />
            共 {formatNumber(users.length)} 个账号，其中管理员 {rootCount} 个。删除账号会一并清空该账号的数据目录。
          </p>
        </div>
      )}
    </div>
  );
}
