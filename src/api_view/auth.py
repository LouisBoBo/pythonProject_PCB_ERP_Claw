"""
用户鉴权：JWT + 环境变量用户表。

生产用法：
  AUTH_ENABLED=true
  JWT_SECRET=<强随机串 openssl rand -hex 32>
  AUTH_USERS=[{"user_id":"u1","username":"alice","password":"bcrypt$..."}]

密码格式（verify 按前缀识别）：
  - bcrypt$<hash>  推荐生产（scripts/hash_password.py）
  - $2a$ / $2b$    bcrypt 原生串
  - sha256$<hex>   兼容旧哈希（sha256(jwt_secret:password)）
  - 明文           仅开发；生产启动会拦截
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from agent.settings import settings
from api_view.observability import user_id_ctx

logger = logging.getLogger(__name__)
_bearer = HTTPBearer(auto_error=False)


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)


class UserInfo(BaseModel):
    user_id: str
    username: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserInfo


def _legacy_sha256(password: str) -> str:
    """旧版哈希：sha256(jwt_secret:password)。"""
    return hashlib.sha256(
        (settings.jwt_secret + ":" + password).encode("utf-8")
    ).hexdigest()


def hash_password(password: str) -> str:
    """生成 bcrypt 存储串（带 bcrypt$ 前缀，便于与其它格式共存）。"""
    hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12))
    return "bcrypt$" + hashed.decode("utf-8")


def _verify_bcrypt(plain: str, stored_hash: str) -> bool:
    try:
        return bcrypt.checkpw(
            plain.encode("utf-8"),
            stored_hash.encode("utf-8"),
        )
    except (ValueError, TypeError) as e:
        logger.warning("bcrypt 校验失败: %s", e)
        return False


def verify_password(plain: str, stored: str) -> bool:
    """支持 bcrypt / sha256$ / 明文（开发）。"""
    if not stored:
        return False
    if stored.startswith("bcrypt$"):
        return _verify_bcrypt(plain, stored[7:])
    if stored.startswith("$2a$") or stored.startswith("$2b$") or stored.startswith("$2y$"):
        return _verify_bcrypt(plain, stored)
    if stored.startswith("sha256$"):
        return hmac.compare_digest(_legacy_sha256(plain), stored[7:])
    # 明文仅开发兼容；生产由 settings.validate_startup 拦截配置
    return hmac.compare_digest(plain, stored)


def find_user(username: str) -> Optional[Dict[str, str]]:
    for u in settings.auth_users():
        if u.get("username") == username:
            return u
    return None


def create_access_token(user_id: str, username: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "username": username,
        "iat": now,
        "exp": now + timedelta(hours=settings.jwt_expire_hours),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_token(token: str) -> Dict[str, Any]:
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"无效或过期的令牌: {e}",
        ) from e


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> UserInfo:
    """
    解析当前用户。
    - AUTH_ENABLED=false 时回退到 DEFAULT_USER_*
    - 开启鉴权时必须携带 Bearer Token
    """
    if not settings.auth_enabled:
        user = UserInfo(
            user_id=settings.default_user_id,
            username=settings.default_username,
        )
        user_id_ctx.set(user.user_id)
        return user

    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="未登录，请先获取访问令牌",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_token(credentials.credentials)
    user_id = payload.get("sub")
    username = payload.get("username") or user_id
    if not user_id:
        raise HTTPException(status_code=401, detail="令牌缺少用户标识")

    user = UserInfo(user_id=str(user_id), username=str(username))
    user_id_ctx.set(user.user_id)
    return user


async def get_optional_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> Optional[UserInfo]:
    """健康检查等公开接口可用。"""
    try:
        return await get_current_user(credentials)
    except HTTPException:
        return None
