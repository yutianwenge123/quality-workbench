"""本地账号与登录态。

单机部署没有可用的第三方身份服务，账号必须存在本机：注册、登录、按令牌取用户。
密码只存 PBKDF2 摘要，令牌随机生成并落库（重启后仍然有效），退出即作废。

两种角色：
- root（管理员）：全部权限，包含改模型配置、删数据、管账号这类风险操作
- user（普通用户）：只能看数据、导数据、跑分析、写整改单

数据边界不靠这张表，而是靠「每个账号一份独立数据目录」，见 user_runtime.py；
角色只决定「同一个人的工作台里，哪些按钮能按」。
"""
from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

ITERATIONS = 120_000
TOKEN_DAYS = 30
MIN_PASSWORD = 6

ROLE_ROOT = "root"
ROLE_USER = "user"
ROOT_USERNAME = "root"
# 出厂管理员的初始口令；现场演示直接用，允许用环境变量覆盖
DEFAULT_ROOT_PASSWORD = None  # 首次启动随机生成；也可用 QW_ROOT_PASSWORD 指定

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user',
    salt TEXT NOT NULL,
    digest TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
    token TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
"""


class AuthError(ValueError):
    """可以原样展示给用户的账号错误（用户名重复、密码不对等）。"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _hash(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), ITERATIONS).hex()


class AuthService:
    def __init__(self, data_dir: Path):
        self.path = Path(data_dir) / "accounts.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)
            # 老版本库没有 role 列：就地补上，已有账号一律降为普通用户
            columns = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
            if "role" not in columns:
                conn.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user'")

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    # ------------------------------------------------------------------ 账号
    @staticmethod
    def _clean(username: str, password: str) -> tuple[str, str]:
        username = (username or "").strip()
        password = password or ""
        if not (2 <= len(username) <= 32):
            raise AuthError("账号需要 2～32 个字符")
        if not all(ch.isalnum() or ch in "_.-@" for ch in username):
            raise AuthError("账号只能使用字母、数字和 _ . - @")
        if len(password) < MIN_PASSWORD:
            raise AuthError(f"密码至少 {MIN_PASSWORD} 位")
        return username, password

    def register(self, username: str, password: str, display_name: str | None = None) -> dict:
        username, password = self._clean(username, password)
        salt = secrets.token_hex(16)
        digest = _hash(password, salt)
        user_id = uuid4().hex
        display = (display_name or "").strip() or username
        try:
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO users (id, username, display_name, role, salt, digest, created_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (user_id, username, display, ROLE_USER, salt, digest,
                     _now().isoformat(timespec="seconds")),
                )
        except sqlite3.IntegrityError:
            raise AuthError("这个账号已经有人用了，换一个试试")
        return self._issue({"id": user_id, "username": username, "display_name": display,
                            "role": ROLE_USER})

    def login(self, username: str, password: str) -> dict:
        username = (username or "").strip()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if not row or not secrets.compare_digest(_hash(password or "", row["salt"]), row["digest"]):
            raise AuthError("账号或密码不对")
        return self._issue(self._brief(row))

    def _issue(self, user: dict) -> dict:
        token = secrets.token_urlsafe(32)
        expires = (_now() + timedelta(days=TOKEN_DAYS)).isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.execute("INSERT INTO tokens (token, user_id, created_at, expires_at) VALUES (?,?,?,?)",
                         (token, user["id"], _now().isoformat(timespec="seconds"), expires))
        return {"token": token, "user": user}

    # ------------------------------------------------------------------ 令牌
    def user_of(self, token: str | None) -> dict | None:
        if not token:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT u.id, u.username, u.display_name, u.role, t.expires_at FROM tokens t "
                "JOIN users u ON u.id = t.user_id WHERE t.token=?", (token,)).fetchone()
        if not row:
            return None
        if row["expires_at"] < _now().isoformat(timespec="seconds"):
            self.logout(token)
            return None
        return self._brief(row)

    def logout(self, token: str | None) -> None:
        if not token:
            return
        with self._connect() as conn:
            conn.execute("DELETE FROM tokens WHERE token=?", (token,))

    def known_users(self) -> list[str]:
        """只用于给登录页做提示，不返回任何口令信息。"""
        with self._connect() as conn:
            return [row[0] for row in conn.execute("SELECT username FROM users ORDER BY created_at")]

    # ------------------------------------------------------------ 角色与管理员
    @staticmethod
    def _brief(row) -> dict:
        """从数据库行（或 dict）里抽出可下发给前端的字段，绝不带盐和摘要。"""
        role = (row["role"] if "role" in row.keys() else None) or ROLE_USER
        return {"id": row["id"], "username": row["username"],
                "display_name": row["display_name"], "role": role}

    def ensure_root(self, password: str | None = None) -> dict | None:
        """出厂保障：没有管理员就建一个。

        已经存在管理员时什么都不做——不能因为重启就把人家改过的口令冲回默认值。
        """
        with self._connect() as conn:
            existing_root = conn.execute(
                "SELECT id, username FROM users WHERE role=? LIMIT 1", (ROLE_ROOT,)).fetchone()
            if existing_root:
                return None
            same_name = conn.execute("SELECT id FROM users WHERE username=?",
                                     (ROOT_USERNAME,)).fetchone()
            if same_name:
                # 老库里已经有人占了 root 这个名字：直接升为管理员，不重置口令
                conn.execute("UPDATE users SET role=? WHERE id=?", (ROLE_ROOT, same_name["id"]))
                return {"username": ROOT_USERNAME, "password": None, "created": False}
            pwd = password or os.environ.get("QW_ROOT_PASSWORD") or DEFAULT_ROOT_PASSWORD or secrets.token_urlsafe(9)
            salt = secrets.token_hex(16)
            conn.execute(
                "INSERT INTO users (id, username, display_name, role, salt, digest, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (uuid4().hex, ROOT_USERNAME, "系统管理员", ROLE_ROOT, salt, _hash(pwd, salt),
                 _now().isoformat(timespec="seconds")),
            )
        return {"username": ROOT_USERNAME, "password": pwd, "created": True}

    def list_users(self) -> list[dict]:
        """管理员看的账号清单；不含任何口令与数据内容。"""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, username, display_name, role, created_at FROM users "
                "ORDER BY CASE role WHEN 'root' THEN 0 ELSE 1 END, created_at").fetchall()
        return [dict(row) for row in rows]

    def _root_total(self, conn, exclude: str | None = None) -> int:
        if exclude:
            row = conn.execute("SELECT COUNT(*) FROM users WHERE role=? AND id<>?",
                               (ROLE_ROOT, exclude)).fetchone()
        else:
            row = conn.execute("SELECT COUNT(*) FROM users WHERE role=?", (ROLE_ROOT,)).fetchone()
        return int(row[0])

    def set_role(self, user_id: str, role: str) -> dict:
        if role not in (ROLE_ROOT, ROLE_USER):
            raise AuthError("角色只能是管理员或普通用户")
        with self._connect() as conn:
            row = conn.execute("SELECT id, username, display_name, role FROM users WHERE id=?",
                               (user_id,)).fetchone()
            if not row:
                raise AuthError("账号不存在，可能已经被删除")
            if row["role"] == ROLE_ROOT and role == ROLE_USER and self._root_total(conn, user_id) == 0:
                raise AuthError("系统至少要保留一个管理员账号，先把别人设为管理员再降级")
            conn.execute("UPDATE users SET role=? WHERE id=?", (role, user_id))
            row = conn.execute("SELECT id, username, display_name, role FROM users WHERE id=?",
                               (user_id,)).fetchone()
        return self._brief(row)

    def delete_user(self, user_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute("SELECT id, username, display_name, role FROM users WHERE id=?",
                               (user_id,)).fetchone()
            if not row:
                raise AuthError("账号不存在，可能已经被删除")
            if row["role"] == ROLE_ROOT and self._root_total(conn, user_id) == 0:
                raise AuthError("这是唯一的管理员账号，不能删除")
            conn.execute("DELETE FROM tokens WHERE user_id=?", (user_id,))
            conn.execute("DELETE FROM users WHERE id=?", (user_id,))
        return self._brief(row)

