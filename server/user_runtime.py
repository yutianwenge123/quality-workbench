"""每个账号一份独立的运行时与数据目录。

隔离方式选「物理分目录」而不是「同一张表加 owner 字段」：
数据快照本来就是一个个 SQLite 文件，分目录后一个账号永远打不开另一个账号的文件，
既不会写错过滤条件，也方便备份/迁移/整包删除。目录结构：

    data/platform/accounts.db              账号与令牌
    data/platform/users/<用户ID>/application.db    数据集/会话元数据
    data/platform/users/<用户ID>/datasets/*.db     数据快照
    data/platform/users/<用户ID>/workflow.db       行动项与告警

运行时按需创建并缓存：账号第一次发起请求时才建目录、跑启动自检，登录本身不读写业务数据。
"""
from __future__ import annotations

import threading
from pathlib import Path

from .analysis import AnalysisService
from .connectors import ConnectorRegistry
from .datasets import DatasetService
from .storage import Repository
from .workflow import WorkflowService


class UserRuntime:
    def __init__(self, user: dict, root: Path, settings, *, provider_factory=None, intent_parser=None):
        self.user = user
        self.data_dir = Path(root) / user["id"]
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.repository = Repository(self.data_dir)
        self.datasets = DatasetService(self.repository, ConnectorRegistry())
        self.datasets.bootstrap()
        self.analysis = AnalysisService(self.repository, self.datasets, settings,
                                        provider_factory=provider_factory, intent_parser=intent_parser)
        self.workflow = WorkflowService(self.data_dir, self.datasets)

    def close(self) -> None:
        self.analysis.close()


class RuntimeRegistry:
    def __init__(self, root: Path, settings, *, provider_factory=None, intent_parser=None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.settings = settings
        self.provider_factory = provider_factory
        self.intent_parser = intent_parser
        self._lock = threading.Lock()
        self._cache: dict[str, UserRuntime] = {}

    def get(self, user: dict) -> UserRuntime:
        with self._lock:
            runtime = self._cache.get(user["id"])
            if runtime is None:
                runtime = UserRuntime(user, self.root, self.settings,
                                      provider_factory=self.provider_factory,
                                      intent_parser=self.intent_parser)
                self._cache[user["id"]] = runtime
            return runtime

    def discard(self, user_id: str) -> None:
        with self._lock:
            runtime = self._cache.pop(user_id, None)
        if runtime:
            runtime.close()

    def close_all(self) -> None:
        with self._lock:
            runtimes = list(self._cache.values())
            self._cache.clear()
        for runtime in runtimes:
            runtime.close()


def runtime(request) -> UserRuntime:
    """路由里取当前账号运行时（由鉴权中间件提前挂好）。"""
    return request.state.rt
