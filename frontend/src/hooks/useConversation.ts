import { useCallback, useEffect, useState } from 'react';
import { api, isSessionMissing } from '../api';
import type { Session, Scope } from '../types';

const isPending = (task: { status: string }) =>
  task.status === 'queued' || task.status === 'running';

export function useConversation(
  sessionId: string | null,
  select: (id: string) => void,
  onRefresh: () => void,
  onError: (message: string) => void,
  onLost: () => void,
) {
  const [session, setSession] = useState<Session | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // 首次加载：只在切换会话时取一次
  useEffect(() => {
    setSession(null);
    if (!sessionId) return;
    let active = true;
    api
      .session(sessionId)
      .then((s) => {
        if (active) setSession(s);
      })
      .catch((e) => {
        if (!active) return;
        // 会话在后端已不存在（部署/数据库重置）：静默清理本地残留，不再弹错
        if (isSessionMissing(e)) {
          onLost();
          return;
        }
        onError(e.message);
      });
    return () => {
      active = false;
    };
  }, [sessionId, onError, onLost]);

  const pending =
    submitting || !!session?.tasks?.some((t) => isPending(t));

  // 轮询：只在有任务排队/运行时才轮询，任务结束后立即停止。
  // 后台标签页自动降频，回到前台立刻取一次；连续失败指数退避。
  useEffect(() => {
    if (!sessionId || !pending) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let failures = 0;

    const tick = async () => {
      if (!active) return;
      if (document.hidden) {
        timer = setTimeout(tick, 3000);
        return;
      }
      try {
        const next = await api.session(sessionId);
        if (!active) return;
        setSession(next);
        failures = 0;
        // 任务刚结束：刷新侧栏的标题与时间
        if (!next.tasks?.some((t) => isPending(t))) onRefresh();
      } catch (e) {
        if (!active) return;
        if (isSessionMissing(e)) {
          onLost();
          return;
        }
        // 轮询失败不弹提示，避免网络抖动时反复打扰
        failures += 1;
      }
      if (!active) return;
      const delay = failures ? Math.min(1500 * 2 ** failures, 20000) : 1200;
      timer = setTimeout(tick, delay);
    };

    timer = setTimeout(tick, 700);
    const onVisible = () => {
      if (!document.hidden && active) {
        clearTimeout(timer);
        void tick();
      }
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      active = false;
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [sessionId, pending, onLost, onRefresh]);

  const send = useCallback(
    async (datasetId: string, scope: Scope, question: string, mode: string) => {
      setSubmitting(true);
      try {
        let id = sessionId;
        if (!id) {
          const created = await api.createSession(datasetId, scope);
          id = created.id;
          select(id);
        }
        try {
          await api.ask(id, question, mode);
        } catch (e) {
          if (!isSessionMissing(e)) throw e;
          // 会话已失效：自动新建会话并重发一次，用户无感
          const created = await api.createSession(datasetId, scope);
          id = created.id;
          select(id);
          await api.ask(id, question, mode);
        }
        setSession(await api.session(id));
        onRefresh();
        return true;
      } catch (e) {
        if (isSessionMissing(e)) {
          onLost();
          return false;
        }
        onError((e as Error).message);
        return false;
      } finally {
        setSubmitting(false);
      }
    },
    [sessionId, select, onRefresh, onError, onLost],
  );

  return { session, send, busy: pending };
}
