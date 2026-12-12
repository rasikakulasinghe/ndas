---
title: 'T4: record a client IP the client cannot choose'
type: bugfix
ticket: ''
created: '2026-12-12'
status: built
baseline_revision: 'f7baecdb926b94e9783059ff47422f8849461488'
route: full
route_source: auto
risk: medium
review: quick
review_source: pinned
lenses_ran: [quick]
review_loop_iteration: 0
context: ['AGENTS.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Traces:** ADV-10, ADV-11, EDGE-06, EDGE-07 (theme T4 in CODE_REVIEW_FINDINGS.md)

**Problem:** Two helpers take the left-most `X-Forwarded-For` value, which any client can set, so the login audit log, session list and institution-switch log record an IP the attacker chose. That unvalidated string is also placed in a plain-HTTP URL to ip-api.com, called synchronously (up to 5 s) on every login, failed login and logout. Rate limits read raw `REMOTE_ADDR`: behind a proxy that is the proxy's address, and behind a unix socket it is empty and login raises an error.

**Approach:** One shared helper reads the IP from `REMOTE_ADDR`, or from a header the operator names in `.env` because their proxy overwrites it, and validates it. Audit rows and rate limits both use that helper. The geolocation lookup is removed.

**Decisions (2026-12-12):** Remove the geolocation lookup entirely. Include ADV-10. Implementation and review may use subagents.

**Success signal:** a login sent with a forged `X-Forwarded-For` is logged under the real connection address.

## Boundaries & Constraints

**Always:** Safe by default: with no `.env` change, no request header affects the recorded IP or the rate-limit key. Failing to find an IP never breaks login, logout or an institution switch.

**Never:** Reorder middleware. Rewrite IPs or locations already stored, or drop the location columns. Fix duplicate logout rows (T16) or other settings hardening (misc-security-config). Change any rate.

## I/O & Edge-Case Matrix

| ID | Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----|----------|--------------|---------------------------|----------------|
| ADV-11 | Forged header, default settings | `X-Forwarded-For: 6.6.6.6`, `REMOTE_ADDR=203.0.113.9` | `203.0.113.9` | No error expected |
| ADV-11 | Trusted header configured | key `HTTP_X_REAL_IP`, header `198.51.100.7` | `198.51.100.7` | No error expected |
| EDGE-07 | Trusted header missing or invalid | `X-Real-IP: ../x` or absent | `REMOTE_ADDR` | Fall back |
| EDGE-07 | Header holds a list | key `HTTP_X_FORWARDED_FOR`, value `6.6.6.6, 1.2.3.4` | `REMOTE_ADDR`, never the left-most entry | Fall back |
| EDGE-07 | No usable address (unix socket, no key set) | `REMOTE_ADDR=''` | `0.0.0.0` | Log a warning; the audit row is still written |
| EDGE-07 | IPv6 | `REMOTE_ADDR=2001:db8::1` | `2001:db8::1` | No error expected |

</frozen-after-approval>

## Code Map

- `ndas/custom_codes/custom_methods.py:185` -- `get_ip_address(request)`: fix here, keep the name. Also used by `getFullDeviceDetails` (`last_login_device`).
- `institution/views.py:32-42,118` -- duplicate `_get_client_ip`; delete and import `get_ip_address`.
- `users/utils.py:5,20-119,147-150` -- `get_enhanced_device_details` calls `get_geolocation_from_ip` (ip-api.com), which calls `_is_private_ip`; nothing else uses them or `requests`.
- `users/models.py:259,475` -- `ip_address` is NOT NULL, and `logoutPage` does not catch logging errors, so a None IP would make logout a 500. Hence the `0.0.0.0` sentinel.
- `users/models.py:339-362` -- location columns already default to blank/null, and `users/admin.py` and the templates handle that; leave them alone.
- `ndas/settings.py:344,484-487` -- `SECURE_PROXY_SSL_HEADER` and `RATELIMIT_*`; follow the `config(...)` style.
- `venv/Lib/site-packages/django_ratelimit/core.py:30` -- `RATELIMIT_IP_META_KEY` accepts a dotted path, called with `request`.
- `DEPLOYMENT.md:535-559,595-675` -- VPS recipe: gunicorn on a unix socket, Nginx already overwrites `X-Real-IP`.
- `env files/.env.production.postgresql.example` -- VPS env template.
- `users/tests/test_security.py` -- `UserSecurityBase` fixtures; `ndas/tests/test_custom_methods.py` -- helper unit tests.

## Tasks & Acceptance

**Execution:**
- [x] `ndas/settings.py` -- add `CLIENT_IP_META_KEY = config('CLIENT_IP_META_KEY', default='REMOTE_ADDR')`, commented "name only a header your proxy overwrites", and `RATELIMIT_IP_META_KEY = 'ndas.custom_codes.custom_methods.get_ip_address'` -- one explicit trust setting
- [x] `ndas/custom_codes/custom_methods.py` -- make `get_ip_address` try that key, then `REMOTE_ADDR`, stripping and validating each with `validate_ipv46_address`; else warn and return `0.0.0.0` -- one rule
- [x] `users/utils.py` -- delete `get_geolocation_from_ip`, `_is_private_ip`, the `requests` import and the location arguments -- EDGE-06
- [x] `institution/views.py` -- replace `_get_client_ip` with `get_ip_address` -- no second copy
- [x] `DEPLOYMENT.md`, `env files/.env.production.postgresql.example` -- set `CLIENT_IP_META_KEY=HTTP_X_REAL_IP` for the Nginx setup and say why -- the socket gives no `REMOTE_ADDR`
- [x] `ndas/tests/test_custom_methods.py` -- unit-test every matrix row
- [x] `users/tests/test_security.py`, `institution/tests/test_context_switching.py` -- test the acceptance criteria through the real login, logout and switch views

**Acceptance Criteria:**
- ADV-11: WHEN a login, failed login or institution switch arrives with a forged `X-Forwarded-For`, the system shall store the connection address in the audit row.
- EDGE-07: WHEN no valid client address is available, the system shall still complete login and logout and write the audit rows.
- EDGE-06: WHEN a login, failed login or logout is logged, the system shall make no outbound request.
- ADV-10: WHILE a trusted header is configured, WHEN one client exhausts the login limit, the system shall still accept a login from another client address.

## Implementation Notes

## Plan Change Log

## Review Triage Log

| # | Finding | Verdict | Route | Evidence |
|---|---------|---------|-------|----------|
| 1 | IPv4-mapped IPv6 addresses (`::ffff:a.b.c.d`) all share one rate-limit bucket | medium | defer | Real: `validate_ipv46_address` accepts them and django-ratelimit masks anything with `:` to /64. Only on dual-stack listeners, and raw `REMOTE_ADDR` was masked the same way before this change. |
| 2 | `CLIENT_IP_META_KEY` missing from `.env.example` and the README's VPS block | medium | patch | Confirmed by search; following the README's VPS block gives the shared `0.0.0.0` bucket. |
| 3 | `requests` pinned but unused | low | patch | This change removed the only import; only tqdm's optional `telegram` extra declares it. Direct deletion. |
| 4 | The no-address warning does not reach `logs/*.log` | medium | defer | Real: `LOGGING` has no root or `ndas` logger, so it goes to stderr (the journal under systemd). Pre-existing, and affects every app logger. |

## Design Notes

A single operator-named header was chosen over counting `X-Forwarded-For` hops: the documented Nginx config already overwrites `X-Real-IP`, and there is no hop count to get wrong.

If a unix-socket deployment forgets the setting, all its clients share the `0.0.0.0` rate-limit bucket. That is stricter, not looser, and the warning names the setting to fix.

## Verification

**Commands:**
- `venv/Scripts/python.exe manage.py test ndas.tests.test_custom_methods users.tests.test_security institution.tests.test_context_switching --noinput` -- expected: all pass
- `git grep -n "HTTP_X_FORWARDED_FOR" -- "*.py"` -- expected: hits in tests only
- `git grep -nE "ip-api|import requests" -- users` -- expected: no hits
