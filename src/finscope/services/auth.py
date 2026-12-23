"""Invite-only multi-tenant authentication: Argon2id passwords, JWT access, HttpOnly refresh sessions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import re
import secrets
from typing import Literal
import uuid

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
import jwt

from finscope.config import Settings
from finscope.storage import DEFAULT_LOCAL_USER_ID, InviteCodeRecord, SQLiteRepository, UserRecord


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PASSWORD_HASHER = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)
REFRESH_COOKIE_NAME = "finscope_refresh"


class AuthError(ValueError):
    """Structured authentication/authorization domain error with safe error code."""

    def __init__(self, code: str, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class CurrentUser:
    """Authenticated principal injected into API routes."""

    user_id: str
    email: str
    display_name: str
    role: Literal["user", "admin"]

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


LOCAL_OWNER_USER = CurrentUser(
    user_id=DEFAULT_LOCAL_USER_ID,
    email="local@finscope.local",
    display_name="本地用户",
    role="admin",
)


def hash_password(password: str) -> str:
    if not isinstance(password, str) or len(password) < 8 or len(password) > 128:
        raise AuthError("invalid_password", "密码长度需在 8 到 128 位之间。")
    return _PASSWORD_HASHER.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bool(_PASSWORD_HASHER.verify(password_hash, password))
    except (VerifyMismatchError, InvalidHashError, ValueError):
        return False


def hash_refresh_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_invite_code(*, prefix: str = "FS") -> str:
    body = secrets.token_hex(4).upper()
    return f"{prefix}-{body[:4]}-{body[4:]}"


def validate_email(email: str) -> str:
    normalized = (email or "").strip().lower()
    if not normalized or len(normalized) > 160 or not _EMAIL_RE.fullmatch(normalized):
        raise AuthError("invalid_email", "请输入有效的邮箱地址。")
    return normalized


def _jwt_secret(settings: Settings) -> str:
    secret = (settings.jwt_secret or "").strip()
    if len(secret) < 32:
        raise AuthError("auth_not_configured", "服务端认证密钥未配置。", status_code=503)
    return secret


def issue_access_token(user: UserRecord | CurrentUser, *, settings: Settings) -> tuple[str, int]:
    now = datetime.now(timezone.utc)
    ttl_seconds = max(60, int(settings.jwt_access_ttl_minutes) * 60)
    payload = {
        "sub": user.user_id,
        "email": user.email,
        "name": user.display_name,
        "role": user.role,
        "jti": uuid.uuid4().hex,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
    }
    token = jwt.encode(payload, _jwt_secret(settings), algorithm="HS256")
    return str(token), ttl_seconds


def decode_access_token(token: str, *, settings: Settings) -> CurrentUser:
    try:
        payload = jwt.decode(token, _jwt_secret(settings), algorithms=["HS256"])
    except jwt.ExpiredSignatureError as exc:
        raise AuthError("token_expired", "登录已过期，请刷新会话。", status_code=401) from exc
    except jwt.InvalidTokenError as exc:
        raise AuthError("invalid_token", "登录凭证无效。", status_code=401) from exc

    user_id = str(payload.get("sub") or "").strip()
    email = str(payload.get("email") or "").strip()
    display_name = str(payload.get("name") or email or user_id).strip()
    role: Literal["user", "admin"] = "admin" if payload.get("role") == "admin" else "user"
    if not user_id:
        raise AuthError("invalid_token", "登录凭证缺少用户标识。", status_code=401)
    return CurrentUser(user_id=user_id, email=email, display_name=display_name, role=role)


class AuthService:
    """Orchestrate invite-only registration, login, session rotation, and invite management."""

    def __init__(self, repository: SQLiteRepository, settings: Settings) -> None:
        self.repository = repository
        self.settings = settings

    def create_admin_account(
        self, *, email: str, password: str, display_name: str = "管理员",
    ) -> UserRecord:
        normalized_email = validate_email(email)
        pw_hash = hash_password(password)
        try:
            return self.repository.create_user(
                email=normalized_email,
                display_name=display_name.strip() or "管理员",
                password_hash=pw_hash,
                role="admin",
            )
        except ValueError as exc:
            if str(exc) == "email_already_registered":
                raise AuthError("email_already_registered", "该邮箱已被注册。", status_code=409) from exc
            raise

    def register_with_invite(
        self,
        *,
        email: str,
        password: str,
        display_name: str,
        invite_code: str,
        user_agent: str = "",
        ip_address: str = "",
    ) -> tuple[UserRecord, str, int, str]:
        normalized_email = validate_email(email)
        cleaned_name = (display_name or "").strip() or normalized_email.split("@", 1)[0]
        if len(cleaned_name) > 40:
            raise AuthError("invalid_display_name", "昵称长度不能超过 40 个字符。")
        if not invite_code or not invite_code.strip():
            raise AuthError("invite_code_required", "内测阶段注册需要填写有效邀请码。")
        pw_hash = hash_password(password)
        try:
            user = self.repository.redeem_invite_and_create_user(
                invite_code=invite_code,
                default_trial_brief_quota=self.settings.default_trial_brief_quota,
                email=normalized_email,
                display_name=cleaned_name,
                password_hash=pw_hash,
            )
        except ValueError as exc:
            code = str(exc)
            messages = {
                "email_already_registered": ("该邮箱已被注册。", 409),
                "invite_code_invalid": ("邀请码无效或已作废。", 400),
                "invite_code_expired": ("邀请码已过期。", 400),
                "invite_code_exhausted": ("邀请码使用次数已达上限。", 400),
            }
            msg, status = messages.get(code, ("注册失败，请核对信息后重试。", 400))
            raise AuthError(code, msg, status_code=status) from exc

        access_token, expires_in, raw_refresh = self._issue_session(
            user, user_agent=user_agent, ip_address=ip_address,
        )
        return user, access_token, expires_in, raw_refresh

    def login(
        self,
        *,
        email: str,
        password: str,
        user_agent: str = "",
        ip_address: str = "",
    ) -> tuple[UserRecord, str, int, str]:
        normalized_email = validate_email(email)
        user = self.repository.get_user_by_email(normalized_email)
        if user is None or not user.is_active or not verify_password(password, user.password_hash):
            raise AuthError("invalid_credentials", "邮箱或密码错误。", status_code=401)
        self.repository.update_user_last_login(user.user_id)
        access_token, expires_in, raw_refresh = self._issue_session(
            user, user_agent=user_agent, ip_address=ip_address,
        )
        return user, access_token, expires_in, raw_refresh

    def refresh_session(
        self,
        *,
        raw_refresh_token: str | None,
        user_agent: str = "",
        ip_address: str = "",
    ) -> tuple[UserRecord, str, int, str]:
        if not raw_refresh_token or not raw_refresh_token.strip():
            raise AuthError("refresh_missing", "登录会话已失效，请重新登录。", status_code=401)
        token_hash = hash_refresh_token(raw_refresh_token.strip())
        session = self.repository.get_user_session_by_token_hash(token_hash)
        now = datetime.now()
        if session is None or session.revoked_at is not None or session.expires_at < now:
            raise AuthError("refresh_invalid", "登录会话已过期或已退出，请重新登录。", status_code=401)
        user = self.repository.get_user_by_id(session.user_id)
        if user is None or not user.is_active:
            self.repository.revoke_user_session(session.session_id)
            raise AuthError("account_disabled", "当前账号不可用。", status_code=403)
        # Rotate refresh token on every refresh for replay protection.
        if not self.repository.revoke_user_session(session.session_id):
            raise AuthError("refresh_invalid", "登录会话已过期或已退出，请重新登录。", status_code=401)
        access_token, expires_in, next_refresh = self._issue_session(
            user, user_agent=user_agent, ip_address=ip_address,
        )
        return user, access_token, expires_in, next_refresh

    def logout(self, *, raw_refresh_token: str | None) -> None:
        if not raw_refresh_token or not raw_refresh_token.strip():
            return
        session = self.repository.get_user_session_by_token_hash(
            hash_refresh_token(raw_refresh_token.strip())
        )
        if session is not None:
            self.repository.revoke_user_session(session.session_id)

    def create_invite(
        self,
        *,
        created_by_user_id: str,
        max_uses: int = 1,
        expires_days: int | None = 30,
        note: str = "",
        code: str | None = None,
        initial_brief_quota: int | None = None,
    ) -> InviteCodeRecord:
        expires_at = (
            datetime.now() + timedelta(days=int(expires_days))
            if expires_days is not None and int(expires_days) > 0
            else None
        )
        return self.repository.create_invite_code(
            initial_brief_quota=initial_brief_quota,
            code=(code or generate_invite_code()).strip().upper(),
            created_by_user_id=created_by_user_id,
            max_uses=max_uses,
            note=note,
            expires_at=expires_at,
        )

    def _issue_session(
        self, user: UserRecord, *, user_agent: str, ip_address: str,
    ) -> tuple[str, int, str]:
        access_token, expires_in = issue_access_token(user, settings=self.settings)
        raw_refresh = secrets.token_urlsafe(48)
        expires_at = datetime.now() + timedelta(days=int(self.settings.refresh_token_ttl_days))
        self.repository.create_user_session(
            user_id=user.user_id,
            refresh_token_hash=hash_refresh_token(raw_refresh),
            expires_at=expires_at,
            user_agent=user_agent,
            ip_address=ip_address,
        )
        return access_token, expires_in, raw_refresh


def brief_quota(user: UserRecord | CurrentUser, *, cloud: bool) -> dict[str, int | bool | None]:
    if not cloud or user.role == "admin":
        return dict(total=0, used=0, reserved=0, remaining=None, unlimited=True)
    if not isinstance(user, UserRecord):
        raise ValueError("Quota requires a persisted user")
    return dict(total=user.brief_quota_total, used=user.brief_quota_used,
                reserved=user.brief_quota_reserved, remaining=user.brief_quota_remaining,
                unlimited=False)
