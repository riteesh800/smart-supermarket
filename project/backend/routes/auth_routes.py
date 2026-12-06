"""
Authentication API routes — Production-Grade Email/Password & Google OAuth 2.0 (Authorization Code + PKCE)
Features:
- Full Google OAuth 2.0 Authorization Code flow with PKCE (RFC 7636) & OpenID Connect
- Cryptographically verified Google ID tokens (signature, issuer, audience, exp, nonce, email_verified, clock-skew tolerant)
- Account resolution supporting automatic registration, login, legacy passwordless Google repair, and explicit account linking
- Secure, single-use state tokens protecting against CSRF and replay attacks, plus origin-aware frontend redirect support
- PBKDF2-HMAC-SHA256 password hashing with 120,000 rounds and unique random salts
- Constant-time hash comparison (hmac.compare_digest) resisting timing attacks
- 256-bit cryptographically secure session tokens stored as SHA-256 hashes in DB
- Thread-safe rate limiting / brute-force protection by email and client IP
- Profile updates, password change/setup, logout-all-devices, and token-based password reset
"""

import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import smtplib
import sys
import threading
import time
from email.message import EmailMessage
from typing import Dict, List, Optional
from urllib.parse import quote, urlencode, urlparse

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import RedirectResponse
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) + "/..")
from auth import extract_bearer_token, hash_session_token, normalize_email
from database import (
    AccountLinkingTicket,
    OAuthAccount,
    OAuthState,
    PasswordResetToken,
    User,
    UserSession,
    get_db,
)
from routes.upload import get_feature_flags

router = APIRouter(prefix="/api/auth", tags=["auth"])

# ──────────────────────────── CONFIGURATION & CONSTANTS ────────────────────────────

GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
GOOGLE_REDIRECT_URI = os.environ.get("GOOGLE_REDIRECT_URI", "").strip()
FRONTEND_URL = os.environ.get("FRONTEND_URL", "http://localhost:5173").strip().rstrip("/")
CORS_ORIGINS_RAW = os.environ.get("CORS_ORIGINS", "*").strip()

PBKDF2_ITERATIONS = 120_000
LEGACY_SALT = "SMARTMART_AUTH_SALT_v3"
SESSION_DURATION_SECONDS = 30 * 24 * 60 * 60  # 30 days
RESET_TOKEN_DURATION_SECONDS = 15 * 60  # 15 minutes
MIN_PASSWORD_LENGTH = 6
MAX_PASSWORD_LENGTH = 128

EMAIL_REGEX = re.compile(
    r"^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)+$"
)

# Thread-safe in-memory rate-limiter: { key: [timestamp, ...] }
_RATE_LIMIT_LOCK = threading.Lock()
FAILED_LOGIN_ATTEMPTS: Dict[str, List[float]] = {}
MAX_FAILED_ATTEMPTS = 5
MAX_IP_FAILED_ATTEMPTS = 15
LOCKOUT_DURATION_SECONDS = 60

_GOOGLE_CERT_REQUEST = google_requests.Request()


# ──────────────────────────── RATE LIMITING HELPERS ────────────────────────────

def get_client_ip(request: Optional[Request]) -> str:
    """Extract client IP safely, accounting for reverse proxies like Render/Vercel."""
    if not request:
        return "unknown"
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        first_hop = forwarded.split(",")[0].strip()
        if first_hop:
            return first_hop[:64]
    if request.client and request.client.host:
        return str(request.client.host)[:64]
    return "unknown"


def _prune_attempts_locked(now: float):
    """Evict stale rate-limit records to keep memory bounded."""
    if len(FAILED_LOGIN_ATTEMPTS) <= 256:
        return
    stale_keys = [
        k for k, ts_list in FAILED_LOGIN_ATTEMPTS.items()
        if not ts_list or (now - ts_list[-1]) >= LOCKOUT_DURATION_SECONDS
    ]
    for k in stale_keys:
        del FAILED_LOGIN_ATTEMPTS[k]


def check_rate_limit(key: str, max_attempts: int = MAX_FAILED_ATTEMPTS):
    """Enforce rate limiting against brute-force guessing."""
    now = time.time()
    with _RATE_LIMIT_LOCK:
        attempts = FAILED_LOGIN_ATTEMPTS.get(key, [])
        recent = [t for t in attempts if now - t < LOCKOUT_DURATION_SECONDS]
        if recent:
            FAILED_LOGIN_ATTEMPTS[key] = recent
        elif key in FAILED_LOGIN_ATTEMPTS:
            del FAILED_LOGIN_ATTEMPTS[key]

        if len(recent) >= max_attempts:
            wait_time = int(LOCKOUT_DURATION_SECONDS - (now - recent[0]))
            raise HTTPException(
                status_code=429,
                detail=f"Too many failed attempts. Please wait {max(1, wait_time)} seconds before trying again.",
            )


def record_failed_attempt(key: str):
    now = time.time()
    with _RATE_LIMIT_LOCK:
        attempts = [t for t in FAILED_LOGIN_ATTEMPTS.get(key, []) if now - t < LOCKOUT_DURATION_SECONDS]
        attempts.append(now)
        FAILED_LOGIN_ATTEMPTS[key] = attempts
        _prune_attempts_locked(now)


def clear_failed_attempts(key: str):
    with _RATE_LIMIT_LOCK:
        FAILED_LOGIN_ATTEMPTS.pop(key, None)


# ──────────────────────────── VALIDATION & CRYPTO HELPERS ────────────────────────────

def validate_email_address(email: Optional[str]) -> str:
    """Normalize and strictly validate email format."""
    clean = (email or "").strip().lower()
    if (
        not clean
        or len(clean) > 254
        or ".." in clean
        or not EMAIL_REGEX.match(clean)
    ):
        raise HTTPException(status_code=400, detail="Please provide a valid email address.")
    local_part, domain_part = clean.split("@", 1)
    if len(local_part) > 64 or "." not in domain_part:
        raise HTTPException(status_code=400, detail="Please provide a valid email address.")
    tld = domain_part.rsplit(".", 1)[-1]
    if len(tld) < 2 or tld.isdigit():
        raise HTTPException(status_code=400, detail="Please provide a valid email domain.")
    return clean


def validate_password_strength(password: Optional[str], email: Optional[str] = None):
    """Enforce production-safe password bounds without blocking valid passphrases."""
    if not password or not password.strip():
        raise HTTPException(status_code=400, detail="Password cannot be empty or whitespace only.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise HTTPException(
            status_code=400,
            detail=f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.",
        )
    if len(password) > MAX_PASSWORD_LENGTH:
        raise HTTPException(
            status_code=400,
            detail=f"Password must not exceed {MAX_PASSWORD_LENGTH} characters.",
        )
    if email and password.strip().lower() == email.strip().lower():
        raise HTTPException(
            status_code=400,
            detail="Password cannot be the same as your email address.",
        )


def validate_display_name(name: Optional[str], fallback_email: str) -> str:
    """Clean and validate display name, deriving from email if omitted."""
    collapsed = re.sub(r"\s+", " ", (name or "").strip())
    if not collapsed:
        return derive_name_from_email(fallback_email)
    if len(collapsed) > 100:
        raise HTTPException(status_code=400, detail="Name must be 100 characters or fewer.")
    return collapsed


def hash_password(password: str, salt: Optional[str] = None) -> str:
    """Hash password using PBKDF2-HMAC-SHA256 with 120,000 rounds and unique random salt."""
    if not salt:
        salt = secrets.token_hex(16)
    derived = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        PBKDF2_ITERATIONS,
    ).hex()
    return f"pbkdf2:sha256:{PBKDF2_ITERATIONS}${salt}${derived}"


def verify_password(password: str, stored_hash: Optional[str]) -> bool:
    """Verify password against stored hash using constant-time comparison."""
    if not stored_hash or not password:
        return False
    try:
        if stored_hash.startswith("pbkdf2:sha256:"):
            parts = stored_hash.split("$")
            if len(parts) == 3:
                header, salt, expected_key = parts
                iterations = int(header.split(":")[-1])
                calc_key = hashlib.pbkdf2_hmac(
                    "sha256",
                    password.encode("utf-8"),
                    salt.encode("utf-8"),
                    iterations,
                ).hex()
                return hmac.compare_digest(calc_key, expected_key)
        # Legacy SHA-256 fallback (transparently upgraded on login)
        legacy_hash = hashlib.sha256((LEGACY_SALT + password).encode("utf-8")).hexdigest()
        return hmac.compare_digest(legacy_hash, stored_hash)
    except Exception:
        return False


def derive_name_from_email(email: str) -> str:
    """Derive clean human-readable username from email address."""
    if not email or "@" not in email:
        return "User"
    prefix = email.split("@")[0].strip()
    cleaned = re.sub(r"[._-]+", " ", prefix).strip()
    cleaned = re.sub(r"(?<=[a-zA-Z])\d+", "", cleaned).strip()
    if not cleaned:
        cleaned = prefix
    return cleaned.title()[:100]


def parse_user_state(state_data: Optional[str]) -> dict:
    try:
        parsed = json.loads(state_data or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def build_user_payload(user: User) -> dict:
    """Serialize User ORM object to safe public profile payload."""
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "auth_provider": user.auth_provider,
        "avatar_url": user.avatar_url,
        "has_password": bool(user.password_hash),
        "created_at": user.created_at,
        "last_login_at": user.last_login_at,
        "state_data": parse_user_state(user.state_data),
    }


def create_user_session(db: Session, user_id: str) -> str:
    """Generate 256-bit random session token, store its SHA-256 hash, and return raw token."""
    raw_token = secrets.token_hex(32)
    now = time.time()
    try:
        db.query(UserSession).filter(
            UserSession.user_id == user_id,
            UserSession.expires_at < now,
        ).delete(synchronize_session=False)
    except Exception:
        db.rollback()

    session = UserSession(
        token=hash_session_token(raw_token),
        user_id=user_id,
        created_at=now,
        expires_at=now + SESSION_DURATION_SECONDS,
    )
    db.add(session)
    db.commit()
    return raw_token


def get_user_from_token(token: Optional[str], db: Session) -> Optional[User]:
    """Retrieve authenticated user from Bearer session token (supports hashed and legacy raw tokens)."""
    clean_token = extract_bearer_token(token)
    if not clean_token or clean_token.startswith("guest_"):
        return None
    token_hash = hash_session_token(clean_token)
    session = db.query(UserSession).filter(
        UserSession.token.in_([token_hash, clean_token]),
        UserSession.expires_at > time.time(),
    ).first()
    if not session:
        return None
    return db.query(User).filter(User.id == session.user_id).first()


def find_user_by_email(db: Session, email_str: str) -> Optional[User]:
    """Case-insensitive lookup by raw email or canonical normalized Gmail ID."""
    if not email_str:
        return None
    raw = email_str.strip().lower()
    canon = normalize_email(raw)
    try:
        return db.query(User).filter(
            (func.lower(User.canonical_email) == canon)
            | (func.lower(User.email) == raw)
            | (func.lower(User.email) == canon)
        ).first()
    except Exception:
        db.rollback()
        try:
            return db.query(User).filter(
                (func.lower(User.email) == raw) | (func.lower(User.email) == canon)
            ).first()
        except Exception:
            db.rollback()
            return None


def restore_user_data_flags(db: Session, user: User):
    """Synchronize user's state_data.has_data with actual isolated DB tables."""
    uid = user.id
    try:
        flags = get_feature_flags(user_id=uid, db=db)
        user_state = parse_user_state(user.state_data)
        has_data = bool(flags and flags.get("has_data"))
        if user_state.get("has_data") != has_data:
            user_state["has_data"] = has_data
            user.state_data = json.dumps(user_state)
            db.commit()
    except Exception as e:
        print(f"[restore_user_data_flags notice]: {e}")


# ──────────────────────────── GOOGLE OAUTH 2.0 HELPERS ────────────────────────────

def generate_pkce_pair() -> tuple[str, str]:
    """Generate PKCE code_verifier and code_challenge using SHA-256 (RFC 7636)."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return verifier, challenge


def sanitize_dest(dest: Optional[str]) -> str:
    """Prevent open redirects by permitting only safe relative destination paths."""
    if not dest or not isinstance(dest, str):
        return "/"
    cleaned = dest.strip()
    if not cleaned.startswith("/") or cleaned.startswith("//") or cleaned.startswith("/\\"):
        return "/"
    return cleaned


def _is_allowed_frontend_origin(origin: str) -> bool:
    """Validate candidate frontend redirect origin against strict allowlist rules."""
    if not origin:
        return False
    try:
        parsed = urlparse(origin.strip())
    except Exception:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False

    normalized = f"{parsed.scheme}://{parsed.netloc}".rstrip("/").lower()
    configured = FRONTEND_URL.lower()
    if normalized == configured:
        return True

    if CORS_ORIGINS_RAW and CORS_ORIGINS_RAW != "*":
        allowed = {o.strip().rstrip("/").lower() for o in CORS_ORIGINS_RAW.split(",") if o.strip()}
        if normalized in allowed:
            return True

    host = (parsed.hostname or "").lower()
    if host in ("localhost", "127.0.0.1"):
        return True

    # Permit preview deployments belonging to the configured Vercel app
    configured_host = (urlparse(configured).hostname or "").lower()
    if configured_host.endswith(".vercel.app") and host.endswith(".vercel.app"):
        base_prefix = configured_host.split("-")[0]
        if base_prefix and host.startswith(base_prefix):
            return True

    return False


def resolve_frontend_url(request: Request, requested_origin: Optional[str] = None) -> str:
    """Determine safe frontend redirect target from explicit origin, headers, or FRONTEND_URL."""
    candidates = [requested_origin]
    origin_hdr = request.headers.get("origin")
    if origin_hdr:
        candidates.append(origin_hdr)
    referer_hdr = request.headers.get("referer")
    if referer_hdr:
        parsed_ref = urlparse(referer_hdr)
        if parsed_ref.scheme and parsed_ref.netloc:
            candidates.append(f"{parsed_ref.scheme}://{parsed_ref.netloc}")

    for cand in candidates:
        if cand and _is_allowed_frontend_origin(cand):
            parsed = urlparse(cand.strip())
            return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")

    return FRONTEND_URL


def resolve_redirect_uri(request: Request) -> str:
    """Return exact configured redirect URI or derive backend callback URL from request."""
    if GOOGLE_REDIRECT_URI:
        return GOOGLE_REDIRECT_URI
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    host = request.headers.get("x-forwarded-host", request.url.netloc).split(",")[0].strip()
    return f"{proto}://{host}/api/auth/google/callback"


def cleanup_expired_states(db: Session):
    """Prune expired OAuth state sessions, linking tickets, and reset tokens."""
    now = time.time()
    try:
        db.query(OAuthState).filter(OAuthState.expires_at < now).delete(synchronize_session=False)
        db.query(AccountLinkingTicket).filter(AccountLinkingTicket.expires_at < now).delete(synchronize_session=False)
        db.query(PasswordResetToken).filter(PasswordResetToken.expires_at < now).delete(synchronize_session=False)
        db.commit()
    except Exception:
        db.rollback()


def verify_google_token(id_token_str: str, client_id: Optional[str] = None) -> Optional[dict]:
    """Cryptographically verify Google ID token (signature, issuer, audience, expiry, skew)."""
    if not id_token_str or len(id_token_str) < 20:
        return None
    target_aud = client_id or GOOGLE_CLIENT_ID or None
    try:
        claims = google_id_token.verify_oauth2_token(
            id_token_str,
            _GOOGLE_CERT_REQUEST,
            audience=target_aud,
            clock_skew_in_seconds=60,
        )
        iss = claims.get("iss", "")
        if iss not in ("accounts.google.com", "https://accounts.google.com"):
            return None
        return claims
    except Exception as e:
        print(f"[AUTH NOTE] verify_oauth2_token note: {e}")
        # Fallback to Google OAuth2 tokeninfo service
        try:
            resp = httpx.get(
                "https://oauth2.googleapis.com/tokeninfo",
                params={"id_token": id_token_str},
                timeout=6.0,
            )
            if resp.status_code == 200:
                payload = resp.json()
                iss = payload.get("iss", "")
                if iss in ("accounts.google.com", "https://accounts.google.com"):
                    if target_aud and payload.get("aud") != target_aud:
                        return None
                    return payload
        except Exception:
            pass
    return None


def _create_oauth_state_record(
    db: Session,
    request: Request,
    prompt: str,
    dest: str,
    frontend_origin: Optional[str],
) -> tuple[str, str]:
    """Create and persist OAuthState + return (state, google_auth_url)."""
    cleanup_expired_states(db)
    state = secrets.token_urlsafe(32)
    verifier, challenge = generate_pkce_pair()
    nonce = secrets.token_urlsafe(32)
    redirect_uri = resolve_redirect_uri(request)
    safe_dest = sanitize_dest(dest)
    target_frontend = resolve_frontend_url(request, frontend_origin)
    allowed_prompts = {"select_account", "consent", "none", "login"}
    safe_prompt = prompt if prompt in allowed_prompts else "select_account"

    oauth_state = OAuthState(
        state=state,
        code_verifier=verifier,
        nonce=nonce,
        redirect_uri=redirect_uri,
        dest=safe_dest,
        frontend_url=target_frontend,
        created_at=time.time(),
        expires_at=time.time() + 600,
    )
    db.add(oauth_state)
    db.commit()

    params = {
        "client_id": GOOGLE_CLIENT_ID,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": safe_prompt,
        "nonce": nonce,
        "access_type": "online",
    }
    auth_url = f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"
    return state, auth_url


def _resolve_google_user_account(
    db: Session,
    google_sub: str,
    google_email: str,
    google_name: str,
    google_avatar: Optional[str],
) -> tuple[str, Optional[User], Optional[str]]:
    """
    Resolve verified Google identity against local user records:
    - Case 1: Linked OAuthAccount exists -> log in user.
    - Case 2: No user with email -> register new Google user + link OAuthAccount.
    - Case 3a: Existing user with NO password set (e.g. legacy Google user) -> repair/link OAuthAccount & log in.
    - Case 3b: Existing password-protected user -> issue explicit AccountLinkingTicket.
    - Case 4: Existing user linked to a DIFFERENT Google sub -> reject as identity_mismatch.
    """
    now_str = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    canonical_google_email = normalize_email(google_email)

    # Case 1: Check if Google sub is already linked
    oauth_acc = None
    try:
        oauth_acc = db.query(OAuthAccount).filter(
            OAuthAccount.provider == "google",
            OAuthAccount.provider_user_id == google_sub,
        ).first()
    except Exception as oa_err:
        print(f"[-] Notice checking oauth_acc: {oa_err}")
        db.rollback()

    if oauth_acc:
        user = db.query(User).filter(User.id == oauth_acc.user_id).first()
        if not user:
            return ("orphan_oauth", None, None)

        user.last_login_at = now_str
        if google_avatar:
            user.avatar_url = google_avatar
        if oauth_acc.email != google_email:
            oauth_acc.email = google_email
        oauth_acc.updated_at = now_str
        db.commit()
        return ("login", user, None)

    # Check if user exists with this email / canonical Gmail ID
    existing_user = find_user_by_email(db, google_email)

    if not existing_user:
        # Case 2: New user -> automatically register
        user_id = secrets.token_hex(16)
        initial_state = {
            "has_data": False,
            "active_panel": "home",
            "registered_at": now_str,
        }
        new_user = User(
            id=user_id,
            email=google_email,
            canonical_email=canonical_google_email,
            name=google_name,
            auth_provider="google",
            password_hash=None,
            avatar_url=google_avatar,
            created_at=now_str,
            last_login_at=now_str,
            state_data=json.dumps(initial_state),
        )
        new_oauth = OAuthAccount(
            id=secrets.token_hex(16),
            user_id=user_id,
            provider="google",
            provider_user_id=google_sub,
            email=google_email,
            email_verified=1,
            created_at=now_str,
            updated_at=now_str,
        )
        try:
            db.add(new_user)
            db.flush()
            db.add(new_oauth)
            db.commit()
            return ("register", new_user, None)
        except IntegrityError:
            db.rollback()
            # Concurrent callback may have created the user or OAuth link
            oauth_retry = db.query(OAuthAccount).filter(
                OAuthAccount.provider == "google",
                OAuthAccount.provider_user_id == google_sub,
            ).first()
            if oauth_retry:
                user_retry = db.query(User).filter(User.id == oauth_retry.user_id).first()
                if user_retry:
                    return ("login", user_retry, None)
            existing_user = find_user_by_email(db, google_email)
            if not existing_user:
                raise

    # Existing user found by email. Check if linked to a different Google sub
    existing_oauth = None
    try:
        existing_oauth = db.query(OAuthAccount).filter(
            OAuthAccount.user_id == existing_user.id,
            OAuthAccount.provider == "google",
        ).first()
    except Exception:
        db.rollback()

    if existing_oauth and existing_oauth.provider_user_id != google_sub:
        # Case 4: A different Google identity is already linked to this email
        return ("identity_mismatch", existing_user, None)

    if not existing_user.password_hash:
        # Case 3a: Passwordless account (e.g., pre-migration Google account) -> safely link & log in
        if not existing_oauth:
            link_oauth = OAuthAccount(
                id=secrets.token_hex(16),
                user_id=existing_user.id,
                provider="google",
                provider_user_id=google_sub,
                email=google_email,
                email_verified=1,
                created_at=now_str,
                updated_at=now_str,
            )
            db.add(link_oauth)
        existing_user.last_login_at = now_str
        if google_avatar:
            existing_user.avatar_url = google_avatar
        if not existing_user.name or existing_user.name == "User":
            existing_user.name = google_name
        db.commit()
        return ("login", existing_user, None)

    # Case 3b: Email belongs to an existing password-protected account.
    # Require explicit password verification before linking Google sub.
    ticket_str = secrets.token_urlsafe(32)
    linking_ticket = AccountLinkingTicket(
        ticket=ticket_str,
        user_id=existing_user.id,
        provider="google",
        provider_user_id=google_sub,
        email=google_email,
        avatar_url=google_avatar,
        created_at=time.time(),
        expires_at=time.time() + 600,
    )
    db.add(linking_ticket)
    db.commit()
    return ("linking_required", existing_user, ticket_str)


# ──────────────────────────── EMAIL DELIVERY HELPER ────────────────────────────

def _is_email_delivery_configured() -> bool:
    resend_key = os.environ.get("RESEND_API_KEY", "").strip()
    smtp_host = os.environ.get("SMTP_HOST", "").strip()
    smtp_user = os.environ.get("SMTP_USER", "").strip()
    smtp_pass = os.environ.get("SMTP_PASS", "").strip()
    return bool(resend_key or (smtp_host and smtp_user and smtp_pass))


def _send_password_reset_email(to_email: str, reset_url: str, reset_token: str) -> bool:
    """Send password reset instructions via Resend or SMTP if configured."""
    resend_key = os.environ.get("RESEND_API_KEY", "").strip()
    email_from = os.environ.get("EMAIL_FROM", "").strip() or os.environ.get("SMTP_USER", "").strip() or "no-reply@smartmart.ai"
    subject = "Reset your SmartMart AI password"
    text_body = (
        "You requested a password reset for your SmartMart AI account.\n\n"
        f"Click the link below within 15 minutes to choose a new password:\n{reset_url}\n\n"
        f"Or enter this reset code in the app:\n{reset_token}\n\n"
        "If you did not request this, you can safely ignore this email."
    )

    if resend_key:
        try:
            resp = httpx.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {resend_key}"},
                json={"from": email_from, "to": [to_email], "subject": subject, "text": text_body},
                timeout=10.0,
            )
            return 200 <= resp.status_code < 300
        except Exception as exc:
            print(f"[EMAIL DELIVERY ERROR - Resend]: {exc}")
            return False

    smtp_host = os.environ.get("SMTP_HOST", "").strip()
    smtp_port = int(os.environ.get("SMTP_PORT", "587") or 587)
    smtp_user = os.environ.get("SMTP_USER", "").strip()
    smtp_pass = os.environ.get("SMTP_PASS", "").strip()
    if smtp_host and smtp_user and smtp_pass:
        try:
            msg = EmailMessage()
            msg["Subject"] = subject
            msg["From"] = email_from
            msg["To"] = to_email
            msg.set_content(text_body)
            with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
                server.starttls()
                server.login(smtp_user, smtp_pass)
                server.send_message(msg)
            return True
        except Exception as exc:
            print(f"[EMAIL DELIVERY ERROR - SMTP]: {exc}")
            return False

    return False


# ──────────────────────────── REQUEST SCHEMAS ────────────────────────────

class RegisterRequest(BaseModel):
    email: str
    password: str
    name: Optional[str] = None
    confirm_password: Optional[str] = None


class LoginRequest(BaseModel):
    email: str
    password: str


class GoogleAuthRequest(BaseModel):
    id_token: Optional[str] = None
    email: Optional[str] = None
    name: Optional[str] = None
    avatar_url: Optional[str] = None


class LinkAccountRequest(BaseModel):
    ticket: str
    password: str


class SaveStateRequest(BaseModel):
    state_data: dict


class CheckEmailRequest(BaseModel):
    email: str


class UpdateProfileRequest(BaseModel):
    name: str


class ChangePasswordRequest(BaseModel):
    current_password: Optional[str] = None
    new_password: str


class ForgotPasswordRequest(BaseModel):
    email: str
    frontend_origin: Optional[str] = None


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str


# ──────────────────────────── GOOGLE OAUTH ENDPOINTS ────────────────────────────

@router.get("/google/config-status")
def google_config_status(request: Request):
    """Return whether Google OAuth credentials are configured on the backend."""
    is_configured = bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET)
    return {
        "configured": is_configured,
        "client_id": GOOGLE_CLIENT_ID if is_configured else None,
        "redirect_uri": resolve_redirect_uri(request),
        "frontend_url": resolve_frontend_url(request),
    }


@router.get("/google/url")
def get_google_auth_url(
    request: Request,
    prompt: str = "select_account",
    dest: str = "/",
    frontend_origin: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """Generate real Google OAuth 2.0 Authorization URL with PKCE and state protection."""
    if not GOOGLE_CLIENT_ID or not GOOGLE_CLIENT_SECRET:
        return {
            "configured": False,
            "redirect_uri": resolve_redirect_uri(request),
            "message": "Google OAuth is not configured on the backend. Please set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET.",
        }

    state, auth_url = _create_oauth_state_record(db, request, prompt, dest, frontend_origin)
    return {"configured": True, "auth_url": auth_url, "state": state}


@router.get("/google")
def initiate_google_oauth(
    request: Request,
    prompt: str = "select_account",
    dest: str = "/",
    frontend_origin: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """Initiate Google OAuth 2.0 Authorization Code flow and redirect to Google account chooser."""
    target_frontend = resolve_frontend_url(request, frontend_origin)
    if not GOOGLE_CLIENT_ID or not GOOGLE_CLIENT_SECRET:
        msg = "Google OAuth credentials are not configured on the backend. Please configure GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET."
        return RedirectResponse(
            url=f"{target_frontend}/?auth_status=config_required&message={quote(msg)}",
            status_code=302,
        )

    _, auth_url = _create_oauth_state_record(db, request, prompt, dest, frontend_origin)
    return RedirectResponse(url=auth_url, status_code=302)


@router.get("/google/callback")
async def google_oauth_callback(
    request: Request,
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
    error_description: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """Handle Google OAuth 2.0 Authorization Code callback."""
    target_frontend = FRONTEND_URL
    try:
        # 1. Handle user cancellation or provider error
        if error:
            if error == "access_denied":
                msg = "Google sign-in was canceled."
                return RedirectResponse(
                    url=f"{target_frontend}/?auth_status=error&error_code=access_denied&message={quote(msg)}",
                    status_code=302,
                )
            err_msg = error_description or error or "Google authorization was not completed."
            return RedirectResponse(
                url=f"{target_frontend}/?auth_status=error&error_code={quote(error)}&message={quote(err_msg)}",
                status_code=302,
            )

        if not code or not state:
            return RedirectResponse(
                url=f"{target_frontend}/?auth_status=error&message={quote('Missing authorization code or state parameter.')}",
                status_code=302,
            )

        # 2. Validate and consume OAuth state (single-use CSRF protection)
        oauth_state = None
        try:
            oauth_state = db.query(OAuthState).filter(OAuthState.state == state).first()
        except Exception as state_err:
            print(f"[-] Notice checking oauth_state: {state_err}")
            db.rollback()

        if oauth_state and getattr(oauth_state, "frontend_url", None):
            target_frontend = oauth_state.frontend_url.rstrip("/")

        if not oauth_state or time.time() > oauth_state.expires_at:
            if oauth_state:
                try:
                    db.delete(oauth_state)
                    db.commit()
                except Exception:
                    db.rollback()
            return RedirectResponse(
                url=f"{target_frontend}/?auth_status=error&message={quote('OAuth session invalid or expired. Please try again.')}",
                status_code=302,
            )

        code_verifier = oauth_state.code_verifier
        expected_nonce = oauth_state.nonce
        redirect_uri = oauth_state.redirect_uri
        dest = sanitize_dest(oauth_state.dest)

        try:
            db.delete(oauth_state)
            db.commit()
        except Exception:
            db.rollback()

        if not GOOGLE_CLIENT_ID or not GOOGLE_CLIENT_SECRET:
            return RedirectResponse(
                url=f"{target_frontend}/?auth_status=config_required&message={quote('Google OAuth is not configured on the server.')}",
                status_code=302,
            )

        # 3. Exchange authorization code for tokens at Google's endpoint
        token_url = "https://oauth2.googleapis.com/token"
        token_payload = {
            "code": code,
            "client_id": GOOGLE_CLIENT_ID,
            "client_secret": GOOGLE_CLIENT_SECRET,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
            "code_verifier": code_verifier,
        }

        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.post(token_url, data=token_payload)
            if resp.status_code != 200:
                error_json = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
                desc = error_json.get("error_description") or error_json.get("error") or f"Token exchange failed ({resp.status_code})"
                return RedirectResponse(
                    url=f"{target_frontend}/?auth_status=error&message={quote(desc)}",
                    status_code=302,
                )
            token_data = resp.json()
        except Exception:
            return RedirectResponse(
                url=f"{target_frontend}/?auth_status=error&message={quote('Failed to communicate with Google authentication servers.')}",
                status_code=302,
            )

        id_token_str = token_data.get("id_token")
        if not id_token_str:
            return RedirectResponse(
                url=f"{target_frontend}/?auth_status=error&message={quote('Google did not return an identity token.')}",
                status_code=302,
            )

        # 4. Cryptographically verify Google ID token (offloaded from event loop)
        claims = await asyncio.to_thread(verify_google_token, id_token_str, GOOGLE_CLIENT_ID)
        if not claims:
            return RedirectResponse(
                url=f"{target_frontend}/?auth_status=error&message={quote('Google identity token verification failed.')}",
                status_code=302,
            )

        if claims.get("nonce") and claims.get("nonce") != expected_nonce:
            return RedirectResponse(
                url=f"{target_frontend}/?auth_status=error&message={quote('ID token nonce verification mismatch.')}",
                status_code=302,
            )

        email_verified = claims.get("email_verified")
        if email_verified is not True and str(email_verified).lower() not in ("true", "1"):
            return RedirectResponse(
                url=f"{target_frontend}/?auth_status=error&message={quote('Your Google email address is not verified.')}",
                status_code=302,
            )

        google_sub = claims.get("sub")
        raw_google_email = (claims.get("email") or "").strip().lower()
        google_name = claims.get("name") or derive_name_from_email(raw_google_email)
        google_avatar = claims.get("picture")

        if not google_sub or not raw_google_email:
            return RedirectResponse(
                url=f"{target_frontend}/?auth_status=error&message={quote('Google account information is incomplete.')}",
                status_code=302,
            )

        # 5. Account resolution
        outcome, user, ticket_str = _resolve_google_user_account(
            db, google_sub, raw_google_email, google_name, google_avatar
        )

        if outcome == "orphan_oauth":
            return RedirectResponse(
                url=f"{target_frontend}/?auth_status=error&message={quote('User account associated with this Google identity was not found.')}",
                status_code=302,
            )
        if outcome == "identity_mismatch":
            msg = "This email is already associated with a different Google account. Please use your original login method."
            return RedirectResponse(
                url=f"{target_frontend}/?auth_status=error&error_code=identity_mismatch&message={quote(msg)}",
                status_code=302,
            )
        if outcome == "linking_required":
            return RedirectResponse(
                url=f"{target_frontend}/?auth_status=linking_required&email={quote(raw_google_email)}&ticket={ticket_str}&dest={quote(dest)}",
                status_code=302,
            )

        token = create_user_session(db, user.id)
        if outcome == "login":
            restore_user_data_flags(db, user)
        return RedirectResponse(
            url=f"{target_frontend}/?auth_status=success&auth_token={token}&dest={quote(dest)}",
            status_code=302,
        )

    except Exception as e:
        import traceback
        print(f"[GOOGLE AUTH CALLBACK CRITICAL ERROR]: {traceback.format_exc()}")
        try:
            db.rollback()
        except Exception:
            pass
        err_msg = f"Sign-in encountered an unexpected issue: {str(e)}"
        return RedirectResponse(
            url=f"{target_frontend}/?auth_status=error&message={quote(err_msg)}",
            status_code=302,
        )


@router.post("/google/link")
def link_google_account(
    req: LinkAccountRequest,
    request: Request = None,
    db: Session = Depends(get_db),
):
    """Explicitly link an existing password account to a verified Google identity."""
    ticket = db.query(AccountLinkingTicket).filter(
        AccountLinkingTicket.ticket == req.ticket,
        AccountLinkingTicket.expires_at > time.time(),
    ).first()

    if not ticket:
        raise HTTPException(
            status_code=400,
            detail="Account linking ticket has expired or is invalid. Please try signing in with Google again.",
        )

    user = db.query(User).filter(User.id == ticket.user_id).first()
    if not user:
        db.delete(ticket)
        db.commit()
        raise HTTPException(status_code=404, detail="User account not found.")

    rate_key = f"email:{normalize_email(user.email)}"
    ip_key = f"ip:{get_client_ip(request)}"
    check_rate_limit(rate_key)
    check_rate_limit(ip_key, max_attempts=MAX_IP_FAILED_ATTEMPTS)

    if not user.password_hash or not verify_password(req.password, user.password_hash):
        record_failed_attempt(rate_key)
        record_failed_attempt(ip_key)
        raise HTTPException(status_code=401, detail="Incorrect password. Account linking failed.")

    clear_failed_attempts(rate_key)
    clear_failed_attempts(ip_key)

    existing_sub = db.query(OAuthAccount).filter(
        OAuthAccount.provider == ticket.provider,
        OAuthAccount.provider_user_id == ticket.provider_user_id,
    ).first()

    if existing_sub:
        db.delete(ticket)
        db.commit()
        raise HTTPException(
            status_code=400,
            detail="This Google account is already linked to another SmartMart user.",
        )

    now_str = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    new_oauth = OAuthAccount(
        id=secrets.token_hex(16),
        user_id=user.id,
        provider=ticket.provider,
        provider_user_id=ticket.provider_user_id,
        email=ticket.email,
        email_verified=1,
        created_at=now_str,
        updated_at=now_str,
    )
    db.add(new_oauth)

    if ticket.avatar_url and not user.avatar_url:
        user.avatar_url = ticket.avatar_url
    user.last_login_at = now_str
    db.delete(ticket)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Google account linking conflicted with an existing link.")

    token = create_user_session(db, user.id)
    restore_user_data_flags(db, user)

    return {
        "status": "success",
        "message": "Google account successfully linked!",
        "token": token,
        "user": build_user_payload(user),
    }


@router.post("/google")
def google_auth_direct(req: GoogleAuthRequest, db: Session = Depends(get_db)):
    """Direct Google ID Token verification endpoint (supports Google Identity Services / Mobile clients)."""
    if not req.id_token:
        raise HTTPException(status_code=400, detail="A valid verified Google ID token is required.")

    google_payload = verify_google_token(req.id_token, GOOGLE_CLIENT_ID)
    if not google_payload:
        raise HTTPException(
            status_code=401,
            detail="Google authentication token could not be verified by Google. Please try again.",
        )

    email_verified = google_payload.get("email_verified")
    if email_verified is not True and str(email_verified).lower() not in ("true", "1"):
        raise HTTPException(status_code=401, detail="Your Google email address is not verified.")

    verified_email = (google_payload.get("email") or "").strip().lower()
    google_sub = google_payload.get("sub")
    if not verified_email or not google_sub:
        raise HTTPException(status_code=400, detail="A valid verified Google ID token is required.")

    verified_name = (
        req.name.strip()
        if req.name and req.name.strip()
        else (google_payload.get("name") or derive_name_from_email(verified_email))
    )
    verified_avatar = google_payload.get("picture")

    outcome, user, ticket_str = _resolve_google_user_account(
        db, google_sub, verified_email, verified_name, verified_avatar
    )

    if outcome == "orphan_oauth":
        raise HTTPException(status_code=404, detail="User account not found.")
    if outcome == "identity_mismatch":
        raise HTTPException(
            status_code=400,
            detail="This email is already associated with a different Google account.",
        )
    if outcome == "linking_required":
        return {
            "status": "linking_required",
            "email": verified_email,
            "ticket": ticket_str,
            "message": "Please verify your existing SmartMart password to link your Google account.",
        }

    token = create_user_session(db, user.id)
    if outcome == "login":
        restore_user_data_flags(db, user)

    return {
        "status": "success",
        "token": token,
        "user": build_user_payload(user),
    }


# ──────────────────────────── EMAIL / PASSWORD ENDPOINTS ────────────────────────────

@router.post("/check-email")
def check_email(req: CheckEmailRequest, db: Session = Depends(get_db)):
    """Check if an account already exists for an email address."""
    raw = (req.email or "").strip().lower()
    user = find_user_by_email(db, raw)
    if user:
        return {
            "exists": True,
            "name": user.name,
            "auth_provider": user.auth_provider,
            "has_password": bool(user.password_hash),
            "avatar_url": user.avatar_url,
        }
    return {
        "exists": False,
        "suggested_name": derive_name_from_email(raw),
    }


@router.post("/register")
def register(
    req: RegisterRequest,
    request: Request = None,
    db: Session = Depends(get_db),
):
    """Register a new user account with Email and Password."""
    client_ip = get_client_ip(request)
    ip_reg_key = f"reg_ip:{client_ip}"
    check_rate_limit(ip_reg_key, max_attempts=20)

    raw_email = validate_email_address(req.email)
    validate_password_strength(req.password, email=raw_email)
    if req.confirm_password is not None and req.password != req.confirm_password:
        raise HTTPException(status_code=400, detail="Passwords do not match.")

    existing = find_user_by_email(db, raw_email)
    if existing:
        if existing.auth_provider == "google" and not existing.password_hash:
            raise HTTPException(
                status_code=409,
                detail="An account with this email already exists via Google Sign-In. Please continue with Google to sign in.",
            )
        raise HTTPException(
            status_code=409,
            detail="An account with this email/Gmail address already exists. Please sign in.",
        )

    canon_email = normalize_email(raw_email)
    name = validate_display_name(req.name, raw_email)
    user_id = secrets.token_hex(16)
    now_str = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    initial_state = {
        "has_data": False,
        "active_panel": "home",
        "registered_at": now_str,
    }

    user = User(
        id=user_id,
        email=raw_email,
        canonical_email=canon_email,
        name=name,
        auth_provider="email",
        password_hash=hash_password(req.password),
        avatar_url=None,
        created_at=now_str,
        last_login_at=now_str,
        state_data=json.dumps(initial_state),
    )

    try:
        db.add(user)
        db.commit()
        db.refresh(user)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="An account with this email/Gmail address already exists. Please sign in.",
        )

    record_failed_attempt(ip_reg_key)
    token = create_user_session(db, user.id)

    return {
        "status": "success",
        "token": token,
        "user": build_user_payload(user),
    }


@router.post("/login")
def login(
    req: LoginRequest,
    request: Request = None,
    db: Session = Depends(get_db),
):
    """Authenticate existing user via Email & Password with rate-limiting and timing attack defense."""
    raw_email = validate_email_address(req.email)
    if not req.password:
        raise HTTPException(status_code=400, detail="Please enter your password.")
    if len(req.password) > MAX_PASSWORD_LENGTH:
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    canon_email = normalize_email(raw_email)
    email_key = f"email:{canon_email}"
    ip_key = f"ip:{get_client_ip(request)}"
    check_rate_limit(email_key)
    check_rate_limit(ip_key, max_attempts=MAX_IP_FAILED_ATTEMPTS)

    user = find_user_by_email(db, raw_email)
    if not user:
        record_failed_attempt(email_key)
        record_failed_attempt(ip_key)
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    if not user.password_hash:
        raise HTTPException(
            status_code=400,
            detail="This account was registered using Google Sign-In. Please sign in with Google.",
        )

    if not verify_password(req.password, user.password_hash):
        record_failed_attempt(email_key)
        record_failed_attempt(ip_key)
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    clear_failed_attempts(email_key)
    clear_failed_attempts(ip_key)

    if not user.password_hash.startswith("pbkdf2:sha256:"):
        user.password_hash = hash_password(req.password)

    user.last_login_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    db.commit()

    token = create_user_session(db, user.id)
    restore_user_data_flags(db, user)

    return {
        "status": "success",
        "token": token,
        "user": build_user_payload(user),
    }


# ──────────────────────────── PASSWORD RESET & ACCOUNT MANAGEMENT ────────────────────────────

@router.post("/forgot-password")
def forgot_password(
    req: ForgotPasswordRequest,
    request: Request = None,
    db: Session = Depends(get_db),
):
    """Request a password reset email (requires SMTP or Resend configured on server)."""
    raw_email = validate_email_address(req.email)
    canon_email = normalize_email(raw_email)
    rate_key = f"reset:{canon_email}"
    ip_key = f"reset_ip:{get_client_ip(request)}"
    check_rate_limit(rate_key, max_attempts=3)
    check_rate_limit(ip_key, max_attempts=10)
    record_failed_attempt(rate_key)
    record_failed_attempt(ip_key)

    if not _is_email_delivery_configured():
        raise HTTPException(
            status_code=503,
            detail="Password reset emails are not configured on this server yet. If your email uses Google, please click 'Continue with Google' to sign in.",
        )

    user = find_user_by_email(db, raw_email)
    if user and user.password_hash:
        raw_token = secrets.token_urlsafe(32)
        token_hash = hash_session_token(raw_token)
        now = time.time()
        db.query(PasswordResetToken).filter(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used_at.is_(None),
        ).delete(synchronize_session=False)
        db.add(PasswordResetToken(
            token_hash=token_hash,
            user_id=user.id,
            created_at=now,
            expires_at=now + RESET_TOKEN_DURATION_SECONDS,
            used_at=None,
        ))
        db.commit()

        target_frontend = resolve_frontend_url(request, req.frontend_origin) if request else FRONTEND_URL
        reset_url = f"{target_frontend}/?reset_token={quote(raw_token)}"
        _send_password_reset_email(user.email, reset_url, raw_token)

    return {
        "status": "success",
        "message": "If an email-registered account matches that address, password reset instructions have been sent.",
    }


@router.post("/reset-password")
def reset_password(req: ResetPasswordRequest, db: Session = Depends(get_db)):
    """Verify a single-use password reset token and update user's password."""
    clean_token = (req.token or "").strip()
    if not clean_token:
        raise HTTPException(status_code=400, detail="Reset token is required.")

    token_hash = hash_session_token(clean_token)
    now = time.time()
    reset_entry = db.query(PasswordResetToken).filter(
        PasswordResetToken.token_hash == token_hash,
        PasswordResetToken.used_at.is_(None),
        PasswordResetToken.expires_at > now,
    ).first()

    if not reset_entry:
        raise HTTPException(status_code=400, detail="Reset token is invalid or has expired.")

    user = db.query(User).filter(User.id == reset_entry.user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User account not found.")

    validate_password_strength(req.new_password, email=user.email)
    user.password_hash = hash_password(req.new_password)
    reset_entry.used_at = now

    # Revoke all existing sessions after password reset
    db.query(UserSession).filter(UserSession.user_id == user.id).delete(synchronize_session=False)
    db.commit()

    return {
        "status": "success",
        "message": "Your password has been reset. Please sign in with your new password.",
    }


@router.get("/me")
def get_me(authorization: Optional[str] = Header(None), db: Session = Depends(get_db)):
    """Validate current session token and return user profile and state."""
    user = get_user_from_token(authorization, db)
    if not user:
        raise HTTPException(status_code=401, detail="Session expired or invalid. Please sign in.")

    return {
        "status": "success",
        "user": build_user_payload(user),
    }


@router.patch("/profile")
@router.post("/profile")
def update_profile(
    req: UpdateProfileRequest,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    """Update authenticated user's display name."""
    user = get_user_from_token(authorization, db)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated.")

    cleaned = re.sub(r"\s+", " ", (req.name or "").strip())
    if len(cleaned) < 2 or len(cleaned) > 100:
        raise HTTPException(status_code=400, detail="Name must be between 2 and 100 characters.")

    user.name = cleaned
    db.commit()
    return {
        "status": "success",
        "user": build_user_payload(user),
    }


@router.post("/change-password")
def change_password(
    req: ChangePasswordRequest,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    """Change password or set an initial password for a Google-registered account."""
    user = get_user_from_token(authorization, db)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated.")

    if user.password_hash:
        if not req.current_password or not verify_password(req.current_password, user.password_hash):
            raise HTTPException(status_code=401, detail="Current password is incorrect.")

    validate_password_strength(req.new_password, email=user.email)
    user.password_hash = hash_password(req.new_password)
    db.commit()

    return {
        "status": "success",
        "message": "Password updated successfully.",
        "user": build_user_payload(user),
    }


@router.post("/save-state")
def save_user_state(
    req: SaveStateRequest,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    """Save persistent user UI state across sessions."""
    user = get_user_from_token(authorization, db)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated.")

    current_state = parse_user_state(user.state_data)
    current_state.update(req.state_data)
    current_state["last_saved_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    user.state_data = json.dumps(current_state)
    db.commit()

    return {"status": "success", "state_data": current_state}


@router.post("/logout")
def logout(authorization: Optional[str] = Header(None), db: Session = Depends(get_db)):
    """Terminate current session. Preserves user data securely for next login."""
    clean_token = extract_bearer_token(authorization)
    if clean_token and not clean_token.startswith("guest_"):
        token_hash = hash_session_token(clean_token)
        db.query(UserSession).filter(
            UserSession.token.in_([token_hash, clean_token])
        ).delete(synchronize_session=False)
        db.commit()

    return {"status": "success", "message": "Logged out successfully"}


@router.post("/logout-all")
def logout_all_devices(authorization: Optional[str] = Header(None), db: Session = Depends(get_db)):
    """Revoke all active sessions for the authenticated user."""
    user = get_user_from_token(authorization, db)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated.")

    db.query(UserSession).filter(UserSession.user_id == user.id).delete(synchronize_session=False)
    db.commit()
    return {"status": "success", "message": "Signed out from all devices."}
