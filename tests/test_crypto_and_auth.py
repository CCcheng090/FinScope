"""Unit tests for AES-256-GCM BYOK crypto, Argon2id/JWT auth, invite redemption, and CLI."""

from __future__ import annotations

from datetime import datetime, timedelta
import json
import secrets

import jwt
import pytest

from finscope.cli import main as cli_main
from finscope.config import Settings
from finscope.services.auth import (
    AuthError,
    AuthService,
    decode_access_token,
    hash_password,
    issue_access_token,
    verify_password,
)
from finscope.storage import SQLiteRepository
from finscope.storage.crypto import (
    decrypt_secret,
    encrypt_secret,
    generate_master_key,
    is_encrypted_secret,
)


def _auth_settings(tmp_path) -> Settings:
    return Settings(
        environment="test",
        database_path=tmp_path / "auth.sqlite3",
        auth_required=True,
        jwt_secret=secrets.token_hex(32),
        master_encryption_key=generate_master_key(),
    )


def test_aes_gcm_roundtrip_random_nonce_aad_and_tamper_detection() -> None:
    key = generate_master_key()
    other_key = generate_master_key()
    plaintext = "sk-byok-secret-value-1234567890"

    ct1 = encrypt_secret(plaintext, master_key=key, aad="user-a:llm_api_key")
    ct2 = encrypt_secret(plaintext, master_key=key, aad="user-a:llm_api_key")

    assert is_encrypted_secret(ct1)
    assert ct1 != ct2  # Random 96-bit nonce per encryption
    assert plaintext not in ct1
    assert decrypt_secret(ct1, master_key=key, aad="user-a:llm_api_key") == plaintext

    # Wrong AAD (cross-user replay protection) must fail
    with pytest.raises(ValueError):
        decrypt_secret(ct1, master_key=key, aad="user-b:llm_api_key")

    # Wrong master key must fail
    with pytest.raises(ValueError):
        decrypt_secret(ct1, master_key=other_key, aad="user-a:llm_api_key")

    # Tampered ciphertext must fail authentication tag check
    tampered = ct1[:-2] + ("AA" if not ct1.endswith("AA") else "BB")
    with pytest.raises(ValueError):
        decrypt_secret(tampered, master_key=key, aad="user-a:llm_api_key")


def test_settings_fail_closed_when_auth_required_without_secrets(tmp_path) -> None:
    with pytest.raises(ValueError, match="FINSCOPE_JWT_SECRET"):
        Settings(database_path=tmp_path / "x.db", auth_required=True, jwt_secret="short")

    with pytest.raises(ValueError, match="FINSCOPE_MASTER_ENCRYPTION_KEY"):
        Settings(
            database_path=tmp_path / "x.db",
            auth_required=True,
            jwt_secret=secrets.token_hex(32),
            master_encryption_key=None,
        )


def test_argon2id_password_and_jwt_expiration(tmp_path) -> None:
    settings = _auth_settings(tmp_path)
    pw_hash = hash_password("StrongPass123!")
    assert pw_hash.startswith("$argon2")
    assert verify_password("StrongPass123!", pw_hash) is True
    assert verify_password("WrongPass123!", pw_hash) is False

    with pytest.raises(AuthError) as short_exc:
        hash_password("short")
    assert short_exc.value.code == "invalid_password"

    repo = SQLiteRepository(settings.database_path)
    admin = AuthService(repo, settings).create_admin_account(
        email="admin@example.com", password="AdminPassword123!", display_name="管理员",
    )
    token, ttl = issue_access_token(admin, settings=settings)
    assert ttl == settings.jwt_access_ttl_minutes * 60
    decoded = decode_access_token(token, settings=settings)
    assert decoded.user_id == admin.user_id
    assert decoded.is_admin is True

    expired_token = jwt.encode(
        {
            "sub": admin.user_id,
            "email": admin.email,
            "name": admin.display_name,
            "role": "admin",
            "exp": int((datetime.now() - timedelta(minutes=5)).timestamp()),
        },
        settings.jwt_secret,
        algorithm="HS256",
    )
    with pytest.raises(AuthError) as exp_exc:
        decode_access_token(expired_token, settings=settings)
    assert exp_exc.value.code == "token_expired"
    assert exp_exc.value.status_code == 401


def test_invite_redemption_limits_expiry_revocation_and_session_rotation(tmp_path) -> None:
    settings = _auth_settings(tmp_path)
    repo = SQLiteRepository(settings.database_path)
    auth = AuthService(repo, settings)
    admin = auth.create_admin_account(email="root@example.com", password="RootPassword123!")

    single_use = auth.create_invite(created_by_user_id=admin.user_id, max_uses=1, expires_days=7, note="beta")
    user_a, access_a, _, refresh_a = auth.register_with_invite(
        email="alice@example.com",
        password="AlicePassword123!",
        display_name="Alice",
        invite_code=single_use.code.lower(),
    )
    assert user_a.role == "user"
    assert decode_access_token(access_a, settings=settings).user_id == user_a.user_id

    # Exhausted invite rejected
    with pytest.raises(AuthError) as exhausted:
        auth.register_with_invite(
            email="bob@example.com",
            password="BobPassword123!",
            display_name="Bob",
            invite_code=single_use.code,
        )
    assert exhausted.value.code == "invite_code_exhausted"

    # Expired invite rejected
    expired_invite = repo.create_invite_code(
        code="FS-EXPD-0001",
        created_by_user_id=admin.user_id,
        max_uses=5,
        expires_at=datetime.now() - timedelta(hours=1),
    )
    with pytest.raises(AuthError) as expired:
        auth.register_with_invite(
            email="bob@example.com",
            password="BobPassword123!",
            display_name="Bob",
            invite_code=expired_invite.code,
        )
    assert expired.value.code == "invite_code_expired"

    # Revoked invite rejected
    revokable = auth.create_invite(created_by_user_id=admin.user_id, max_uses=5)
    assert repo.revoke_invite_code(revokable.code) is True
    with pytest.raises(AuthError) as revoked:
        auth.register_with_invite(
            email="bob@example.com",
            password="BobPassword123!",
            display_name="Bob",
            invite_code=revokable.code,
        )
    assert revoked.value.code == "invite_code_invalid"

    # Refresh token rotation revokes previous token
    _, _, _, refresh_a2 = auth.refresh_session(raw_refresh_token=refresh_a)
    assert refresh_a2 != refresh_a
    with pytest.raises(AuthError) as replayed:
        auth.refresh_session(raw_refresh_token=refresh_a)
    assert replayed.value.code == "refresh_invalid"

    # Logout revokes current refresh token
    auth.logout(raw_refresh_token=refresh_a2)
    with pytest.raises(AuthError) as after_logout:
        auth.refresh_session(raw_refresh_token=refresh_a2)
    assert after_logout.value.code == "refresh_invalid"


def test_cli_create_admin_and_create_invite(tmp_path, monkeypatch, capsys) -> None:
    db_path = tmp_path / "cli-auth.sqlite3"
    monkeypatch.setenv("FINSCOPE_DATABASE_PATH", str(db_path))
    monkeypatch.delenv("FINSCOPE_DATABASE_URL", raising=False)
    monkeypatch.setenv("FINSCOPE_AUTH_REQUIRED", "false")

    rc1 = cli_main(["create-admin", "--email", "ops@example.com", "--password", "OpsPassword123!", "--name", "运维"])
    assert rc1 == 0
    admin_out = json.loads(capsys.readouterr().out)
    assert admin_out["email"] == "ops@example.com"
    assert admin_out["role"] == "admin"

    rc2 = cli_main(["create-invite", "--created-by", "ops@example.com", "--max-uses", "3", "--brief-quota", "7", "--note", "首批"])
    assert rc2 == 0
    invite_out = json.loads(capsys.readouterr().out)
    assert invite_out["code"].startswith("FS-")
    assert invite_out["max_uses"] == 3

    assert invite_out["initial_brief_quota"] == 7
    repo = SQLiteRepository(db_path)
    user = repo.redeem_invite_and_create_user(
        email="trial@example.com", display_name="Trial", password_hash="unused",
        invite_code=invite_out["code"],
    )
    for option, amount, total in [("--add", "2", 9), ("--set-total", "1", 1)]:
        assert cli_main(["grant-quota", "--email", user.email, option, amount]) == 0
        assert json.loads(capsys.readouterr().out)["brief_quota"]["remaining"] == total


@pytest.mark.parametrize("invalid", [-1, True, 0.5])
def test_invalid_default_quota(invalid):
    with pytest.raises(ValueError):
        Settings(default_trial_brief_quota=invalid)

def test_logout_wins_after_refresh_read(tmp_path, monkeypatch):
    settings = _auth_settings(tmp_path)
    repo = SQLiteRepository(settings.database_path)
    auth = AuthService(repo, settings)
    credentials = dict(email="admin@example.com", password="RootPassword123!")
    auth.create_admin_account(**credentials)
    _, _, _, token = auth.login(**credentials)
    other = AuthService(SQLiteRepository(settings.database_path), settings)
    revoke = repo.revoke_user_session

    def logout_first(session_id):
        other.logout(raw_refresh_token=token)
        return revoke(session_id)

    monkeypatch.setattr(repo, "revoke_user_session", logout_first)
    monkeypatch.setattr(auth, "_issue_session", lambda *a, **kw: pytest.fail("issued after logout"))
    with pytest.raises(AuthError) as exc:
        auth.refresh_session(raw_refresh_token=token)
    assert (exc.value.status_code, exc.value.code) == (401, "refresh_invalid")
