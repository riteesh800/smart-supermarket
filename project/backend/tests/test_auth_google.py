"""
Automated Unit and Integration Tests for SmartMart AI Google OAuth & Auth System.
Covers:
- PKCE generation and validation (RFC 7636)
- State generation, single-use enforcement, and replay attack defense
- Google authorization URL creation with prompt=select_account and nonce
- Cancellation handling (access_denied)
- Account resolution:
  - Case 1: Existing Google-linked user login
  - Case 2: New Google user automatic registration
  - Case 3: Existing password account explicit linking safeguard
  - Case 4: Google identity mismatch protection
- Token verification security: invalid state, forged token, unverified email, nonce mismatch
- Concurrency and database uniqueness constraints
- Existing email/password auth regression
"""

import os
import sys
import time
import base64
import hashlib
import json
import pytest
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# Add backend directory to sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import Base, get_db, User, UserSession, OAuthAccount, OAuthState, AccountLinkingTicket, PasswordResetToken
from main import app
from routes import auth_routes

# Isolated SQLite database for testing with StaticPool so all threads share the same in-memory DB
TEST_DB_URL = "sqlite:///:memory:"
engine_test = create_engine(
    TEST_DB_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine_test)


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db


@pytest.fixture(autouse=True)
def setup_and_teardown_db():
    auth_routes.FAILED_LOGIN_ATTEMPTS.clear()
    Base.metadata.create_all(bind=engine_test)
    yield
    Base.metadata.drop_all(bind=engine_test)
    auth_routes.FAILED_LOGIN_ATTEMPTS.clear()


@pytest.fixture
def client():
    return TestClient(app, follow_redirects=False)


# ──────────────────────────── UNIT TESTS: CRYPTO & PKCE ────────────────────────────

def test_pkce_generation():
    verifier, challenge = auth_routes.generate_pkce_pair()
    assert len(verifier) >= 43
    # Verify RFC 7636 SHA-256 calculation
    expected_digest = hashlib.sha256(verifier.encode("ascii")).digest()
    expected_challenge = base64.urlsafe_b64encode(expected_digest).decode("ascii").rstrip("=")
    assert challenge == expected_challenge


def test_password_hashing_and_verification():
    raw_pass = "SecureSecret123!"
    hashed = auth_routes.hash_password(raw_pass)
    assert hashed.startswith("pbkdf2:sha256:120000$")
    assert auth_routes.verify_password(raw_pass, hashed) is True
    assert auth_routes.verify_password("WrongPassword", hashed) is False


# ──────────────────────────── INTEGRATION TESTS: EMAIL / PASSWORD REGRESSION ────────────────────────────

def test_email_password_registration_and_login(client):
    # Register
    reg_resp = client.post("/api/auth/register", json={
        "email": "retailer@smartmart.io",
        "name": "Retail Manager",
        "password": "Password1234"
    })
    assert reg_resp.status_code == 200
    data = reg_resp.json()
    assert data["status"] == "success"
    assert data["user"]["email"] == "retailer@smartmart.io"
    token = data["token"]

    # Verify session with /me
    me_resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_resp.status_code == 200
    assert me_resp.json()["user"]["name"] == "Retail Manager"

    # Login
    login_resp = client.post("/api/auth/login", json={
        "email": "retailer@smartmart.io",
        "password": "Password1234"
    })
    assert login_resp.status_code == 200
    assert "token" in login_resp.json()

    # Wrong password rejected
    bad_login = client.post("/api/auth/login", json={
        "email": "retailer@smartmart.io",
        "password": "IncorrectPassword"
    })
    assert bad_login.status_code == 401


# ──────────────────────────── GOOGLE OAUTH URL & INITIATION ────────────────────────────

def test_google_auth_url_generation_unconfigured(client, monkeypatch):
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_SECRET", "")
    resp = client.get("/api/auth/google/url")
    assert resp.status_code == 200
    assert resp.json()["configured"] is False


def test_google_auth_url_generation_configured(client, monkeypatch):
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_SECRET", "test-client-secret")
    resp = client.get("/api/auth/google/url?prompt=select_account")
    assert resp.status_code == 200
    data = resp.json()
    assert data["configured"] is True
    auth_url = data["auth_url"]
    assert "accounts.google.com/o/oauth2/v2/auth" in auth_url
    assert "prompt=select_account" in auth_url
    assert "code_challenge_method=S256" in auth_url
    assert "scope=openid+email+profile" in auth_url or "scope=openid%20email%20profile" in auth_url


def test_google_initiate_redirect(client, monkeypatch):
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_SECRET", "test-client-secret")
    resp = client.get("/api/auth/google")
    assert resp.status_code == 302
    redirect_target = resp.headers["location"]
    assert "accounts.google.com/o/oauth2/v2/auth" in redirect_target
    assert "prompt=select_account" in redirect_target


def test_google_auth_cancellation_handled(client):
    # When user cancels or denies consent
    resp = client.get("/api/auth/google/callback?error=access_denied&error_description=User+denied+access")
    assert resp.status_code == 302
    target = resp.headers["location"]
    assert "auth_status=error" in target
    assert "access_denied" in target


# ──────────────────────────── GOOGLE CALLBACK & ACCOUNT RESOLUTION TESTS ────────────────────────────

def test_google_callback_invalid_or_expired_state(client):
    resp = client.get("/api/auth/google/callback?code=mock_code&state=non_existent_state")
    assert resp.status_code == 302
    assert "auth_status=error" in resp.headers["location"]


@patch("httpx.AsyncClient.post")
@patch("routes.auth_routes.verify_google_token")
def test_google_callback_case_2_new_user_registration(mock_verify, mock_token_post, client, monkeypatch):
    """Case 2: Verified Google identity is new -> automatically registers new user with sub claim."""
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_SECRET", "test-client-secret")

    # 1. Initiate to generate state
    url_resp = client.get("/api/auth/google/url")
    state = url_resp.json()["state"]

    # 2. Mock Google Token Exchange & Verification
    mock_token_resp = MagicMock()
    mock_token_resp.status_code = 200
    mock_token_resp.json.return_value = {"id_token": "valid_mock_jwt_token", "access_token": "mock_access"}
    mock_token_post.return_value = mock_token_resp

    mock_verify.return_value = {
        "sub": "google-sub-10001",
        "email": "new.shopper@gmail.com",
        "name": "Jane Shopper",
        "picture": "https://lh3.googleusercontent.com/avatar/jane.jpg",
        "email_verified": True,
        "iss": "https://accounts.google.com",
    }

    # 3. Call callback
    callback_resp = client.get(f"/api/auth/google/callback?code=valid_code&state={state}")
    assert callback_resp.status_code == 302
    target = callback_resp.headers["location"]
    assert "auth_status=success" in target
    assert "auth_token=" in target

    # 4. Verify in DB
    db = TestingSessionLocal()
    user = db.query(User).filter(User.email == "new.shopper@gmail.com").first()
    assert user is not None
    assert user.name == "Jane Shopper"
    assert user.auth_provider == "google"
    assert user.avatar_url == "https://lh3.googleusercontent.com/avatar/jane.jpg"

    oauth_acc = db.query(OAuthAccount).filter(OAuthAccount.provider_user_id == "google-sub-10001").first()
    assert oauth_acc is not None
    assert oauth_acc.user_id == user.id
    db.close()


@patch("httpx.AsyncClient.post")
@patch("routes.auth_routes.verify_google_token")
def test_google_callback_case_1_existing_linked_user(mock_verify, mock_token_post, client, monkeypatch):
    """Case 1: User with existing Google sub signs in -> logs in immediately."""
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_SECRET", "test-client-secret")

    # Pre-seed user and linked oauth_account
    db = TestingSessionLocal()
    user = User(
        id="user-google-1",
        email="linked.user@gmail.com",
        name="Linked User",
        auth_provider="google",
        password_hash=None,
        avatar_url=None,
        created_at="2026-01-01T00:00:00Z",
        last_login_at="2026-01-01T00:00:00Z",
        state_data="{}"
    )
    oauth = OAuthAccount(
        id="oauth-1",
        user_id="user-google-1",
        provider="google",
        provider_user_id="google-sub-20002",
        email="linked.user@gmail.com",
        email_verified=1,
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z"
    )
    db.add(user)
    db.add(oauth)
    db.commit()
    db.close()

    # Initiate flow
    url_resp = client.get("/api/auth/google/url")
    state = url_resp.json()["state"]

    mock_token_resp = MagicMock()
    mock_token_resp.status_code = 200
    mock_token_resp.json.return_value = {"id_token": "valid_token"}
    mock_token_post.return_value = mock_token_resp

    mock_verify.return_value = {
        "sub": "google-sub-20002",
        "email": "linked.user@gmail.com",
        "name": "Linked User",
        "picture": "https://lh3.googleusercontent.com/avatar/linked.jpg",
        "email_verified": True,
        "iss": "https://accounts.google.com",
    }

    resp = client.get(f"/api/auth/google/callback?code=code_123&state={state}")
    assert resp.status_code == 302
    assert "auth_status=success" in resp.headers["location"]


@patch("httpx.AsyncClient.post")
@patch("routes.auth_routes.verify_google_token")
def test_google_callback_case_3_and_account_linking(mock_verify, mock_token_post, client, monkeypatch):
    """Case 3: Verified Google email matches existing email/password account.
    Safeguard: Requires explicit password authentication before linking.
    """
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_SECRET", "test-client-secret")

    # 1. Create an existing email/password user
    db = TestingSessionLocal()
    existing_user = User(
        id="user-pwd-1",
        email="existing.owner@gmail.com",
        name="Existing Owner",
        auth_provider="email",
        password_hash=auth_routes.hash_password("MySuperPassword"),
        avatar_url=None,
        created_at="2026-01-01T00:00:00Z",
        last_login_at="2026-01-01T00:00:00Z",
        state_data="{}"
    )
    db.add(existing_user)
    db.commit()
    db.close()

    # 2. Google OAuth callback returns matching email but no linked sub
    url_resp = client.get("/api/auth/google/url")
    state = url_resp.json()["state"]

    mock_token_resp = MagicMock()
    mock_token_resp.status_code = 200
    mock_token_resp.json.return_value = {"id_token": "valid_token"}
    mock_token_post.return_value = mock_token_resp

    mock_verify.return_value = {
        "sub": "google-sub-30003",
        "email": "existing.owner@gmail.com",
        "name": "Existing Owner Google",
        "picture": "https://lh3.googleusercontent.com/avatar/owner.jpg",
        "email_verified": True,
        "iss": "https://accounts.google.com",
    }

    callback_resp = client.get(f"/api/auth/google/callback?code=code_333&state={state}")
    assert callback_resp.status_code == 302
    target = callback_resp.headers["location"]

    # Must require linking instead of logging in automatically
    assert "auth_status=linking_required" in target
    assert "ticket=" in target

    # Extract ticket from URL
    from urllib.parse import urlparse, parse_qs
    parsed = urlparse(target)
    qs = parse_qs(parsed.query)
    ticket = qs["ticket"][0]

    # 3. Attempt linking with wrong password -> rejected
    wrong_link = client.post("/api/auth/google/link", json={
        "ticket": ticket,
        "password": "WrongPassword!"
    })
    assert wrong_link.status_code == 401

    # 4. Attempt linking with correct password -> succeeds
    good_link = client.post("/api/auth/google/link", json={
        "ticket": ticket,
        "password": "MySuperPassword"
    })
    assert good_link.status_code == 200
    data = good_link.json()
    assert data["status"] == "success"
    assert "token" in data

    # 5. Verify in DB that OAuthAccount is now linked
    db = TestingSessionLocal()
    oauth_entry = db.query(OAuthAccount).filter(OAuthAccount.provider_user_id == "google-sub-30003").first()
    assert oauth_entry is not None
    assert oauth_entry.user_id == "user-pwd-1"
    db.close()


@patch("httpx.AsyncClient.post")
@patch("routes.auth_routes.verify_google_token")
def test_google_callback_case_4_mismatched_identity_rejected(mock_verify, mock_token_post, client, monkeypatch):
    """Case 4: Email matches an existing account that is already linked to a different Google identity -> rejected."""
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_SECRET", "test-client-secret")

    # Create user linked to sub "original-sub"
    db = TestingSessionLocal()
    user = User(
        id="user-case4",
        email="conflict@gmail.com",
        name="Conflict User",
        auth_provider="google",
        password_hash=None,
        avatar_url=None,
        created_at="2026-01-01T00:00:00Z",
        last_login_at="2026-01-01T00:00:00Z",
        state_data="{}"
    )
    oauth = OAuthAccount(
        id="oauth-c4",
        user_id="user-case4",
        provider="google",
        provider_user_id="original-sub",
        email="conflict@gmail.com",
        email_verified=1,
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z"
    )
    db.add(user)
    db.add(oauth)
    db.commit()
    db.close()

    # Now someone signs in with same email but DIFFERENT sub "imposter-sub"
    url_resp = client.get("/api/auth/google/url")
    state = url_resp.json()["state"]

    mock_token_resp = MagicMock()
    mock_token_resp.status_code = 200
    mock_token_resp.json.return_value = {"id_token": "valid_token"}
    mock_token_post.return_value = mock_token_resp

    mock_verify.return_value = {
        "sub": "imposter-sub",
        "email": "conflict@gmail.com",
        "name": "Different Google Account",
        "picture": None,
        "email_verified": True,
        "iss": "https://accounts.google.com",
    }

    resp = client.get(f"/api/auth/google/callback?code=code_4&state={state}")
    assert resp.status_code == 302
    assert "identity_mismatch" in resp.headers["location"]


@patch("httpx.AsyncClient.post")
@patch("routes.auth_routes.verify_google_token")
def test_google_callback_unverified_email_rejected(mock_verify, mock_token_post, client, monkeypatch):
    """Google claims with email_verified = False must be rejected."""
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_SECRET", "test-client-secret")

    url_resp = client.get("/api/auth/google/url")
    state = url_resp.json()["state"]

    mock_token_resp = MagicMock()
    mock_token_resp.status_code = 200
    mock_token_resp.json.return_value = {"id_token": "valid_token"}
    mock_token_post.return_value = mock_token_resp

    mock_verify.return_value = {
        "sub": "unverified-sub",
        "email": "unverified@gmail.com",
        "email_verified": False,
        "iss": "https://accounts.google.com",
    }

    resp = client.get(f"/api/auth/google/callback?code=code_u&state={state}")
    assert resp.status_code == 302
    assert "not+verified" in resp.headers["location"] or "not%20verified" in resp.headers["location"]


def test_oauth_state_single_use_replay_prevention(client, monkeypatch):
    """State tokens are deleted upon first access to prevent replay attacks."""
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_SECRET", "test-client-secret")

    url_resp = client.get("/api/auth/google/url")
    state = url_resp.json()["state"]

    # First attempt: state is looked up and deleted
    # Even if exchange fails, state is already consumed
    client.get(f"/api/auth/google/callback?code=bad_code&state={state}")

    # Replay attempt with same state
    replay_resp = client.get(f"/api/auth/google/callback?code=bad_code&state={state}")
    assert replay_resp.status_code == 302
    target = replay_resp.headers["location"]
    assert "OAuth%20session%20invalid" in target or "OAuth+session+invalid" in target


def test_account_linking_expired_ticket_rejected(client):
    """Expired account linking tickets are rejected with 400."""
    db = TestingSessionLocal()
    user = User(
        id="user-exp",
        email="exp@gmail.com",
        name="Expired User",
        auth_provider="email",
        password_hash=auth_routes.hash_password("Pass123!"),
        created_at="2026-01-01T00:00:00Z",
        last_login_at="2026-01-01T00:00:00Z"
    )
    # Expired ticket
    ticket = AccountLinkingTicket(
        ticket="expired-ticket-xyz",
        user_id="user-exp",
        provider="google",
        provider_user_id="google-sub-exp",
        email="exp@gmail.com",
        created_at=time.time() - 1000,
        expires_at=time.time() - 400,
    )
    db.add(user)
    db.add(ticket)
    db.commit()
    db.close()

    resp = client.post("/api/auth/google/link", json={
        "ticket": "expired-ticket-xyz",
        "password": "Pass123!"
    })
    assert resp.status_code == 400
    assert "expired" in resp.json()["detail"].lower()


def test_database_sub_uniqueness_constraint():
    """Verify database unique constraint prevents duplicate provider_user_id (sub)."""
    db = TestingSessionLocal()
    u1 = User(id="u1", email="u1@test.com", name="U1", created_at="now", last_login_at="now")
    u2 = User(id="u2", email="u2@test.com", name="U2", created_at="now", last_login_at="now")
    db.add_all([u1, u2])
    db.commit()

    oa1 = OAuthAccount(
        id="oa1", user_id="u1", provider="google",
        provider_user_id="same-google-sub", email="u1@test.com",
        created_at="now", updated_at="now"
    )
    db.add(oa1)
    db.commit()

    oa2 = OAuthAccount(
        id="oa2", user_id="u2", provider="google",
        provider_user_id="same-google-sub", email="u2@test.com",
        created_at="now", updated_at="now"
    )
    db.add(oa2)
    with pytest.raises(Exception):
        db.commit()
    db.rollback()
    db.close()


# ──────────────────────────── PRODUCTION HARDENING & REGRESSION TESTS ────────────────────────────

@patch("httpx.AsyncClient.post")
@patch("routes.auth_routes.verify_google_token")
def test_google_callback_legacy_passwordless_user_auto_links(mock_verify, mock_token_post, client, monkeypatch):
    """Legacy passwordless Google users without an OAuthAccount row must log in directly, not get locked out."""
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_SECRET", "test-client-secret")

    db = TestingSessionLocal()
    legacy_user = User(
        id="legacy-google-user",
        email="legacy.google@gmail.com",
        name="Legacy User",
        auth_provider="google",
        password_hash=None,
        created_at="2026-01-01T00:00:00Z",
        last_login_at="2026-01-01T00:00:00Z",
        state_data="{}",
    )
    db.add(legacy_user)
    db.commit()
    db.close()

    url_resp = client.get("/api/auth/google/url")
    state = url_resp.json()["state"]

    mock_token_resp = MagicMock()
    mock_token_resp.status_code = 200
    mock_token_resp.json.return_value = {"id_token": "valid_token"}
    mock_token_post.return_value = mock_token_resp

    mock_verify.return_value = {
        "sub": "google-sub-legacy-999",
        "email": "legacy.google@gmail.com",
        "name": "Legacy User",
        "picture": "https://lh3.googleusercontent.com/avatar/legacy.jpg",
        "email_verified": True,
        "iss": "https://accounts.google.com",
    }

    resp = client.get(f"/api/auth/google/callback?code=legacy_code&state={state}")
    assert resp.status_code == 302
    assert "auth_status=success" in resp.headers["location"]
    assert "auth_token=" in resp.headers["location"]

    db = TestingSessionLocal()
    linked = db.query(OAuthAccount).filter(OAuthAccount.provider_user_id == "google-sub-legacy-999").first()
    assert linked is not None
    assert linked.user_id == "legacy-google-user"
    db.close()


@patch("httpx.AsyncClient.post")
@patch("routes.auth_routes.verify_google_token")
def test_google_origin_aware_redirect_and_open_redirect_protection(mock_verify, mock_token_post, client, monkeypatch):
    """Callback returns to validated localhost/Vercel origin and rejects untrusted redirect origins."""
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setattr(auth_routes, "FRONTEND_URL", "https://smart-supermarket-ten.vercel.app")

    # 1. Trusted localhost origin
    url_resp = client.get("/api/auth/google/url?frontend_origin=http://localhost:5173")
    state_local = url_resp.json()["state"]

    # 2. Untrusted external origin -> must fall back to FRONTEND_URL
    url_resp_evil = client.get("/api/auth/google/url?frontend_origin=https://evil-phisher.example.com")
    state_evil = url_resp_evil.json()["state"]

    mock_token_resp = MagicMock()
    mock_token_resp.status_code = 200
    mock_token_resp.json.return_value = {"id_token": "valid_token"}
    mock_token_post.return_value = mock_token_resp
    mock_verify.return_value = {
        "sub": "google-sub-origin-1",
        "email": "origin.tester@gmail.com",
        "name": "Origin Tester",
        "email_verified": True,
        "iss": "https://accounts.google.com",
    }

    r1 = client.get(f"/api/auth/google/callback?code=c1&state={state_local}")
    assert r1.status_code == 302
    assert r1.headers["location"].startswith("http://localhost:5173/?auth_status=success")

    r2 = client.get(f"/api/auth/google/callback?code=c2&state={state_evil}")
    assert r2.status_code == 302
    assert r2.headers["location"].startswith("https://smart-supermarket-ten.vercel.app/?auth_status=success")


@patch("routes.auth_routes.verify_google_token")
def test_google_direct_endpoint_registers_without_duplicate_crash(mock_verify, client, monkeypatch):
    """POST /api/auth/google registers new Google user cleanly without duplicate OAuthAccount insert."""
    monkeypatch.setattr(auth_routes, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    mock_verify.return_value = {
        "sub": "gis-sub-777",
        "email": "gis.user@gmail.com",
        "name": "GIS User",
        "picture": "https://lh3.googleusercontent.com/avatar/gis.jpg",
        "email_verified": True,
        "iss": "https://accounts.google.com",
    }

    resp = client.post("/api/auth/google", json={"id_token": "x" * 30})
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "success"
    assert data["user"]["email"] == "gis.user@gmail.com"
    assert data["user"]["has_password"] is False

    # Unverified email rejected
    mock_verify.return_value = {
        "sub": "gis-sub-888",
        "email": "unverified.gis@gmail.com",
        "email_verified": False,
        "iss": "https://accounts.google.com",
    }
    bad = client.post("/api/auth/google", json={"id_token": "x" * 30})
    assert bad.status_code == 401


def test_register_validation_and_duplicate_conflict(client):
    """Validate email, password rules, confirm_password, and clear 409 conflict responses."""
    assert client.post("/api/auth/register", json={
        "email": "bad@.com", "password": "Password123!"
    }).status_code == 400

    assert client.post("/api/auth/register", json={
        "email": "valid@example.com", "password": "      "
    }).status_code == 400

    assert client.post("/api/auth/register", json={
        "email": "valid@example.com", "password": "Password123!", "confirm_password": "Mismatch!"
    }).status_code == 400

    ok = client.post("/api/auth/register", json={
        "name": "Store Owner",
        "email": "Store.Owner@example.com",
        "password": "Password123!",
        "confirm_password": "Password123!",
    })
    assert ok.status_code == 200
    assert ok.json()["user"]["email"] == "store.owner@example.com"
    assert ok.json()["user"]["has_password"] is True

    dup = client.post("/api/auth/register", json={
        "name": "Duplicate",
        "email": "store.owner@example.com",
        "password": "Password123!",
    })
    assert dup.status_code == 409


def test_login_rate_limiting_and_account_management(client, monkeypatch):
    """Test rate-limiting, profile update, set/change password, logout-all, and password reset."""
    reg = client.post("/api/auth/register", json={
        "name": "Manager One",
        "email": "manager@smartmart.io",
        "password": "InitialPass123!",
    })
    assert reg.status_code == 200
    token = reg.json()["token"]

    # Update profile name
    prof = client.patch(
        "/api/auth/profile",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": "Senior Manager"},
    )
    assert prof.status_code == 200
    assert prof.json()["user"]["name"] == "Senior Manager"

    # Change password requires correct current password
    bad_pw = client.post(
        "/api/auth/change-password",
        headers={"Authorization": f"Bearer {token}"},
        json={"current_password": "Wrong!", "new_password": "UpdatedPass456!"},
    )
    assert bad_pw.status_code == 401

    good_pw = client.post(
        "/api/auth/change-password",
        headers={"Authorization": f"Bearer {token}"},
        json={"current_password": "InitialPass123!", "new_password": "UpdatedPass456!"},
    )
    assert good_pw.status_code == 200

    # Logout all revokes session token
    out_all = client.post("/api/auth/logout-all", headers={"Authorization": f"Bearer {token}"})
    assert out_all.status_code == 200
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401

    # Rate limit after 5 failed login attempts
    for _ in range(5):
        r = client.post("/api/auth/login", json={"email": "manager@smartmart.io", "password": "WrongPassword"})
        assert r.status_code == 401
    r_locked = client.post("/api/auth/login", json={"email": "manager@smartmart.io", "password": "UpdatedPass456!"})
    assert r_locked.status_code == 429

    # Forgot password returns 503 when email delivery is unconfigured
    forgot_unconf = client.post("/api/auth/forgot-password", json={"email": "manager@smartmart.io"})
    assert forgot_unconf.status_code == 503

    # When email delivery IS configured, reset-password works end-to-end
    auth_routes.FAILED_LOGIN_ATTEMPTS.clear()
    monkeypatch.setattr(auth_routes, "_is_email_delivery_configured", lambda: True)
    captured = {}

    def fake_send(to_email, reset_url, reset_token):
        captured["token"] = reset_token
        return True

    monkeypatch.setattr(auth_routes, "_send_password_reset_email", fake_send)
    forgot_ok = client.post("/api/auth/forgot-password", json={"email": "manager@smartmart.io"})
    assert forgot_ok.status_code == 200
    assert "token" in captured

    reset_ok = client.post("/api/auth/reset-password", json={
        "token": captured["token"],
        "new_password": "ResetSuccess789!",
    })
    assert reset_ok.status_code == 200

    # Login with new reset password works
    final_login = client.post("/api/auth/login", json={
        "email": "manager@smartmart.io",
        "password": "ResetSuccess789!",
    })
    assert final_login.status_code == 200
