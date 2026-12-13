"""Phase 3 Security Hardening regression tests:
- QA2-SEC-001: Bounded auth rate limiting (429 + Retry-After, IP + account buckets, reset on success, no X-Forwarded-For spoofing).
- QA2-SEC-002: Legacy Release 1 API gate fails closed (403) when ENABLE_LEGACY_R1_ROUTES is False.
- QA-SEC-002: FastAPI baseline security headers present on health, auth, errors, and V2 responses.
"""
from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

from config import settings
from main import app
from services.auth.rate_limit import SlidingWindowRateLimiter, auth_rate_limiter


def test_sliding_window_rate_limiter_enforces_limit_and_reset():
    lim = SlidingWindowRateLimiter(max_keys=3)
    for _ in range(3):
        allowed, retry = lim.check("k1", limit=3, window_seconds=60)
        assert allowed is True and retry == 0
    allowed, retry = lim.check("k1", limit=3, window_seconds=60)
    assert allowed is False and retry >= 1

    lim.reset_key("k1")
    allowed, _ = lim.check("k1", limit=3, window_seconds=60)
    assert allowed is True

    # Bounded eviction safeguard
    for i in range(10):
        lim.check(f"evict-{i}", limit=5, window_seconds=60)
    assert len(lim._buckets) <= 4


def test_fastapi_baseline_security_headers_present():
    with TestClient(app) as client:
        r_health = client.get("/api/health")
        assert r_health.status_code == 200
        assert r_health.headers["x-content-type-options"] == "nosniff"
        assert r_health.headers["x-frame-options"] == "DENY"
        assert r_health.headers["referrer-policy"] == "strict-origin-when-cross-origin"

        # 401 auth error still carries security headers
        r_unauth = client.get("/api/v2/patient/me")
        assert r_unauth.status_code == 401
        assert r_unauth.headers["x-content-type-options"] == "nosniff"
        assert r_unauth.headers["x-frame-options"] == "DENY"
        assert r_unauth.headers["referrer-policy"] == "strict-origin-when-cross-origin"


def test_legacy_r1_endpoints_blocked_when_disabled(monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_LEGACY_R1_ROUTES", False)
    with TestClient(app) as client:
        for path in (
            "/api/transcribe",
            "/api/synthesize",
            "/api/process-consultation",
            "/api/consultations/consent",
            "/api/consultations/approve",
            "/api/consultations/extract",
        ):
            r = client.post(path, json={})
            assert r.status_code == 403, f"Expected 403 on {path}, got {r.status_code}"
            assert r.headers["x-content-type-options"] == "nosniff"
            assert r.headers["x-frame-options"] == "DENY"

        # Health and V2 auth routes remain unaffected
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/v2/patient/me").status_code == 401


def test_patient_login_rate_limiting_returns_429_and_retry_after(monkeypatch):
    auth_rate_limiter.clear()
    monkeypatch.setattr(settings, "AUTH_RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "AUTH_RATE_LIMIT_IP_MAX", 4)
    monkeypatch.setattr(settings, "AUTH_RATE_LIMIT_ACCOUNT_MAX", 3)
    monkeypatch.setattr(settings, "AUTH_RATE_LIMIT_WINDOW_SECONDS", 60)

    try:
        with TestClient(app) as client:
            for _ in range(3):
                r = client.post(
                    "/api/v2/patient/auth/login",
                    json={"email": "rl-test@example.com", "password": "wrong"},
                    headers={"X-Forwarded-For": "1.2.3.4"},
                )
                assert r.status_code in (401, 503)
            # 4th attempt hits account limit even if attacker spoofs X-Forwarded-For!
            r4 = client.post(
                "/api/v2/patient/auth/login",
                json={"email": "rl-test@example.com", "password": "wrong"},
                headers={"X-Forwarded-For": "9.9.9.9"},
            )
            assert r4.status_code == 429
            assert int(r4.headers["retry-after"]) >= 1
            assert r4.headers["x-content-type-options"] == "nosniff"
    finally:
        auth_rate_limiter.clear()
