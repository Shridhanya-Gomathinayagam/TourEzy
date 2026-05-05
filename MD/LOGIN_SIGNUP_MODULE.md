# Login / Signup Module — Smart Tourist Safety Monitoring System

**Module:** Authentication & User Onboarding  
**Base prefix:** `/api/v1/auth`  
**Key files:**

| Purpose | File |
|---|---|
| API routes / endpoints | `app/api/auth.py` |
| All business logic | `app/services/auth_service.py` |
| Database models | `app/models/user.py` |
| Request / response schemas | `app/schemas/user.py` |
| JWT & password utilities | `app/core/security.py` |
| Configuration & env vars | `app/core/config.py` |
| Alembic migrations | `alembic/versions/` |

---

## Table of Contents

1. [Module Overview](#1-module-overview)
2. [Database Tables](#2-database-tables)
3. [Authentication Mechanism](#3-authentication-mechanism)
4. [Signup Flow](#4-signup-flow)
5. [Login Flow](#5-login-flow)
6. [OTP Verification System](#6-otp-verification-system)
7. [Password Management](#7-password-management)
8. [Session Management](#8-session-management)
9. [Emergency Contacts](#9-emergency-contacts)
10. [User Profile](#10-user-profile)
11. [Account Lifecycle](#11-account-lifecycle)
12. [Security Features Summary](#12-security-features-summary)
13. [Background Cleanup Job](#13-background-cleanup-job)
14. [All Endpoints Reference](#14-all-endpoints-reference)
15. [Configuration Variables](#15-configuration-variables)
16. [Alembic Migration Chain](#16-alembic-migration-chain)

---

## 1. Module Overview

This module is the complete identity and onboarding layer for the SafeTravels app. Every traveler must register here before accessing any other feature.

**Core design principles:**

- **Safety-first** — Phone verification is required before SOS / panic button features activate.
- **Zero friction** — Auth tokens are returned immediately on signup. No second login call needed.
- **Multi-device** — One account can be active on up to 10 devices simultaneously.
- **Full audit trail** — Every security-sensitive action is logged to `auth_audit_logs`.
- **Google OAuth** — Users can sign up and log in via their Google account.
- **Clean phone data** — All phone numbers are validated in E.164 international format.

---

## 2. Database Tables

### `users` — Core identity table

| Column | Type | Nullable | Description |
|---|---|---|---|
| `id` | Integer PK | No | Auto-increment |
| `email` | String UNIQUE | No | Login identifier, validated format |
| `name` | String | No | Full name, 2–100 chars |
| `hashed_password` | String | Yes | bcrypt hash. NULL for Google-only accounts |
| `auth_provider` | String | No | `local` or `google` |
| `google_sub` | String UNIQUE | Yes | Google subject ID |
| `phone_number` | String UNIQUE | No | E.164 format e.g. `+919876543210` |
| `age` | Integer | No | 13–100 |
| `country` | String | No | Country of residence |
| `gender` | String | Yes | Optional, helps assign appropriate responders |
| `nationality` | String | Yes | May differ from country |
| `preferred_language` | String | Yes | Language for alerts |
| `role` | String | No | `traveler` / `police` / `tourism_dept` |
| `is_active` | Boolean | No | False = deactivated account |
| `is_phone_verified` | Boolean | No | OTP confirmed. Required for SOS features |
| `is_email_verified` | Boolean | No | OTP confirmed. Auto-true for Google users |
| `created_at` | DateTime TZ | No | Account creation time |
| `updated_at` | DateTime TZ | Yes | Last profile update time |

---

### `tourists` — Extended traveler profile (1:1 with users)

| Column | Type | Description |
|---|---|---|
| `user_id` | FK → users.id UNIQUE | One tourist row per user |
| `digital_id` | String UNIQUE | App-assigned ID e.g. `DID-A3F12BC9` |
| `kyc_status` | String | `pending` / `verified` / `rejected` |
| `aadhaar_number` | String | 12-digit Indian national ID |
| `passport_number` | String | For international travelers |
| `safety_score` | Float | 0–10, default 8.0, updated by AI service |
| `current_location` | PostGIS POINT | Latest GPS coordinates |

---

### `user_emergency_contacts` — Per-user emergency contacts

Each user can have **1 to 5** contacts. First contact is mandatory at signup.

| Column | Type | Description |
|---|---|---|
| `user_id` | FK → users.id | Contact owner |
| `name` | String | Contact's full name |
| `relation` | String | e.g. `Father`, `Spouse`, `Friend` |
| `phone` | String | E.164 phone, validated |
| `email` | String | Optional contact email |
| `priority` | Integer | 1 = primary, 5 = last resort |
| `is_active` | Boolean | Soft delete — always keep at least 1 |
| `created_at` | DateTime TZ | When this contact was added |

---

### `traveler_profiles` — Preferences for personalised safety (1:1 with users)

| Column | Type | Description |
|---|---|---|
| `traveler_type` | String | `solo` / `group` / `family` / `couple` |
| `travel_style` | String | `budget` / `mid-range` / `luxury` |
| `travel_frequency` | String | `rarely` / `occasionally` / `frequently` |
| `preferred_trip_duration` | String | e.g. `weekend`, `1-2 weeks` |
| `trip_planning_style` | String | `planned` / `spontaneous` |
| `interests` | Text | CSV tags e.g. `hiking,beaches,history` |
| `preferred_climate` | String | `tropical` / `cold` / `moderate` |
| `place_preference` | String | `crowded` / `peaceful` |
| `transport_preference` | String | `flight` / `train` / `road` |
| `has_driving_license` | Boolean | For self-drive trips |
| `medical_info` | Text | Allergies, conditions — shown to emergency responders |
| `biggest_concern` | String | User's stated top safety concern |
| `live_location_sharing` | Boolean | Default ON |
| `sos_alerts_enabled` | Boolean | Default ON |

---

### `auth_sessions` — One row per logged-in device

| Column | Type | Description |
|---|---|---|
| `session_id` | String UNIQUE | UUID created at login |
| `user_id` | FK → users.id | Session owner |
| `device_id` | String | Client-provided device identifier |
| `device_name` | String | e.g. `Priya's Samsung S24` |
| `device_platform` | String | `ios` / `android` / `web` |
| `app_version` | String | e.g. `2.1.0` |
| `refresh_token_hash` | String | SHA-256 of the refresh token |
| `refresh_expires_at` | DateTime TZ | Refresh token expiry |
| `last_used_at` | DateTime TZ | Updated on every token refresh |
| `is_active` | Boolean | False = session ended |

---

### `otp_records` — OTP codes for phone / email verification

| Column | Type | Description |
|---|---|---|
| `identifier` | String | Phone number or email the OTP was sent to |
| `otp_type` | String | `phone_verification` / `email_verification` / `phone_change` |
| `otp_hash` | String | SHA-256 of the 6-digit code (never stored in plain text) |
| `attempts` | Integer | Wrong guess counter, max 3 |
| `expires_at` | DateTime TZ | 10 minutes from creation |
| `verified_at` | DateTime TZ | Set on success (makes it single-use) |

---

### `login_attempts` — Security audit for all login events

| Column | Type | Description |
|---|---|---|
| `email` | String | Email used in the attempt |
| `user_id` | FK nullable | Resolved user if email exists |
| `ip_address` | String | Client IP |
| `device_id` | String | Client device |
| `success` | Boolean | Whether the attempt succeeded |
| `reason` | String | `invalid_credentials` / `inactive_user` / `login_success` / etc. |
| `created_at` | DateTime TZ | Auto-cleaned after 90 days |

---

### `password_reset_tokens` — One-time forgotten password tokens

| Column | Type | Description |
|---|---|---|
| `token_hash` | String UNIQUE | SHA-256 of the raw token sent to email |
| `expires_at` | DateTime TZ | 30 minutes from creation |
| `used_at` | DateTime TZ | Set once used — prevents reuse |

---

### `token_blocklist` — Revoked JWT tokens

| Column | Type | Description |
|---|---|---|
| `jti` | String UNIQUE | JWT ID of the revoked token |
| `token_type` | String | `access` or `refresh` |
| `expires_at` | DateTime TZ | Auto-cleaned when token would have naturally expired |
| `revoked_at` | DateTime TZ | When it was revoked |

---

### `auth_audit_logs` — Immutable security event log

| Column | Type | Description |
|---|---|---|
| `user_id` | FK → users.id | Who triggered the event |
| `event_type` | String | See list below |
| `ip_address` | String | Client IP at event time |
| `device_id` | String | Client device at event time |
| `extra` | JSON | Optional context e.g. `{"old": "+91...", "new": "+91..."}` |

**Logged event types:**  
`signup` · `login` · `logout` · `password_changed` · `phone_verified` · `email_verified` · `phone_changed` · `session_revoked` · `emergency_contact_added` · `account_deactivated` · `account_deleted`

---

## 3. Authentication Mechanism

### JWT Token Pair

Every successful login issues two tokens:

| Token | Default Expiry | Purpose |
|---|---|---|
| **Access Token** | 30 minutes | Sent in `Authorization: Bearer <token>` header on every request |
| **Refresh Token** | 7 days (30 days if `remember_device=true`) | Used only to get a new access token |

**Token payload:**
```json
{
  "sub": "priya@example.com",
  "user_id": 42,
  "sid": "session-uuid-here",
  "jti": "unique-token-id",
  "type": "access",
  "exp": 1746300000
}
```

**Validation on every protected request:**
1. Decode and verify JWT signature against `SECRET_KEY`
2. Confirm `type == "access"`
3. Check `jti` is NOT in `token_blocklist`
4. Load user from DB, confirm `is_active == true`

### Password Security
- Algorithm: **bcrypt** with automatic per-password salting
- Minimum: **10 characters**
- Must contain: uppercase + lowercase + digit + special character
- Validated at signup, change-password, and reset-password

---

## 4. Signup Flow

```
POST /api/v1/auth/signup
```

### Request body

```json
{
  "name": "Priya Sharma",
  "email": "priya@example.com",
  "phone_number": "+919876543210",
  "password": "SecurePass@123",
  "age": 28,
  "country": "India",
  "gender": "Female",
  "nationality": "Indian",
  "preferred_language": "Hindi",
  "aadhaar_number": "123456789012",
  "passport_number": "A1234567",
  "emergency_contact": {
    "name": "Ramesh Sharma",
    "relation": "Father",
    "phone": "+919123456789",
    "email": "ramesh@example.com"
  },
  "traveler_profile": {
    "traveler_type": "solo",
    "travel_style": "budget",
    "interests": ["hiking", "heritage", "street food"],
    "medical_info": "Allergic to penicillin",
    "sos_alerts_enabled": true,
    "live_location_sharing": true
  }
}
```

**Required:** `name`, `email`, `phone_number`, `password`, `age`, `country`, `emergency_contact.name`, `emergency_contact.relation`, `emergency_contact.phone`

**Optional:** `gender`, `nationality`, `preferred_language`, `aadhaar_number`, `passport_number`, `traveler_profile` (entire block optional)

### What happens inside

1. Email uniqueness check
2. Phone number uniqueness check
3. E.164 phone format validated
4. Password strength validated (bcrypt hash stored)
5. Aadhaar validated as exactly 12 digits if provided
6. `users` row created (`is_phone_verified = false`, `is_email_verified = false`)
7. `tourists` row created with unique `digital_id`
8. Emergency contact saved with `priority = 1`
9. Traveler profile saved if provided
10. **6-digit OTP generated and sent to phone via SMS**
11. Auth tokens issued immediately — no second `/login` call needed
12. Audit log entry: `signup`

### Response

```json
{
  "access_token": "eyJ...",
  "refresh_token": "eyJ...",
  "token_type": "bearer",
  "access_token_expires_in": 1800,
  "refresh_token_expires_in": 604800,
  "session_id": "550e8400-e29b-...",
  "user": {
    "id": 42,
    "name": "Priya Sharma",
    "email": "priya@example.com",
    "phone_number": "+919876543210",
    "is_phone_verified": false,
    "is_email_verified": false,
    ...
  },
  "otp_sent": true,
  "message": "Account created. An OTP has been sent to your phone — verify to unlock SOS features."
}
```

> **Important:** The user must call `/auth/verify-otp` with the SMS code to unlock SOS and panic button features.

---

## 5. Login Flow

### Standard Login

```
POST /api/v1/auth/login
```

```json
{
  "email": "priya@example.com",
  "password": "SecurePass@123",
  "remember_device": false,
  "device": {
    "device_id": "device-uuid-from-client",
    "device_name": "Priya's Samsung S24",
    "device_platform": "android",
    "app_version": "2.1.0"
  }
}
```

**What happens:**
1. Rate limit check — max 5 failed attempts per 30 min per email
2. User lookup by email
3. bcrypt password verification
4. Active account check
5. Login attempt recorded in `login_attempts`
6. New session created in `auth_sessions`
7. If active sessions exceed 10, oldest sessions auto-deactivated
8. Audit log: `login`
9. Access + refresh tokens returned

---

### Google Login

```
POST /api/v1/auth/google-login
```

**First-time Google user** — must include `onboarding` block:
```json
{
  "id_token": "<Google ID token from frontend SDK>",
  "remember_device": false,
  "onboarding": {
    "name": "Priya Sharma",
    "email": "priya@gmail.com",
    "phone_number": "+919876543210",
    "age": 28,
    "country": "India",
    "emergency_contact": {
      "name": "Ramesh Sharma",
      "relation": "Father",
      "phone": "+919123456789"
    }
  }
}
```

**Returning Google user** — token only:
```json
{ "id_token": "<Google ID token>" }
```

**Google-specific behaviour:**
- `is_email_verified` set to `true` automatically (Google guarantees email ownership)
- `is_phone_verified` starts as `false` — phone OTP still required
- If a local account with the same email exists, it gets linked to Google automatically

---

### Token Refresh

```
POST /api/v1/auth/refresh
```

```json
{ "refresh_token": "eyJ..." }
```

- Old refresh token immediately revoked (added to blocklist)
- New access + refresh pair issued
- Session `last_used_at` updated

---

## 6. OTP Verification System

### Send OTP

```
POST /api/v1/auth/send-otp
Authorization: Bearer <access_token>
```

**Supported `otp_type` values:**

| `otp_type` | OTP sent to | Effect when verified |
|---|---|---|
| `phone_verification` | User's registered phone | `is_phone_verified = true` — SOS unlocked |
| `email_verification` | User's registered email | `is_email_verified = true` |
| `phone_change` | The **new** phone number | Phone updated + `is_phone_verified = true` |

**For `phone_verification` or `email_verification`:**
```json
{ "otp_type": "phone_verification" }
```

**For `phone_change`:**
```json
{
  "otp_type": "phone_change",
  "new_phone": "+918888888888"
}
```

**Cooldown:** 60 seconds must pass before requesting another OTP to the same identifier.

**Development mode only:** Response includes `dev_otp` field with the actual code.

---

### Verify OTP

```
POST /api/v1/auth/verify-otp
Authorization: Bearer <access_token>
```

```json
{
  "otp_type": "phone_verification",
  "otp_code": "482910"
}
```

**For `phone_change`:**
```json
{
  "otp_type": "phone_change",
  "otp_code": "382910",
  "new_phone": "+918888888888"
}
```

**OTP rules:**
- 6 numeric digits
- Expires in **10 minutes**
- Max **3 wrong attempts** — then must request a new OTP
- **Single-use** — verified OTP cannot be used again
- Code stored as SHA-256 hash only, never plain text

---

## 7. Password Management

### Forgot Password

```
POST /api/v1/auth/forgot-password
```

```json
{ "email": "priya@example.com" }
```

- Always returns the same response regardless of whether email exists (prevents email enumeration)
- Generates a cryptographically secure 48-byte URL-safe token
- Stored as SHA-256 hash with 30-minute expiry
- Development mode: response includes `reset_token`

---

### Reset Password

```
POST /api/v1/auth/reset-password
```

```json
{
  "token": "<token from reset email>",
  "new_password": "NewSecure@456"
}
```

- Token verified against hash, expiry, and `used_at`
- **All active sessions invalidated** on success
- Token marked as used (prevents reuse)
- Google users who reset get `auth_provider` switched to `local`

---

### Change Password (logged in)

```
POST /api/v1/auth/change-password
Authorization: Bearer <access_token>
```

```json
{
  "current_password": "OldPass@123",
  "new_password": "NewPass@456"
}
```

- Current password verified before accepting new one
- **All other sessions invalidated** — current session stays alive
- Audit log: `password_changed`

---

## 8. Session Management

### List Active Sessions

```
GET /api/v1/auth/sessions
Authorization: Bearer <access_token>
```

```json
[
  {
    "session_id": "550e8400-...",
    "device_name": "Priya's Samsung S24",
    "device_platform": "android",
    "app_version": "2.1.0",
    "last_used_at": "2026-05-04T14:22:00Z",
    "created_at": "2026-05-01T10:00:00Z"
  }
]
```

---

### Revoke a Session (remote sign-out)

```
DELETE /api/v1/auth/sessions/{session_id}
Authorization: Bearer <access_token>
```

- Cannot revoke your own current session (use `/logout` for that)
- Audit log: `session_revoked`

---

### Logout

```
POST /api/v1/auth/logout
Authorization: Bearer <access_token>
```

```json
{ "logout_all_devices": false }
```

- `false` — revokes only the current session
- `true` — revokes all sessions across all devices
- Current access token added to blocklist immediately

---

## 9. Emergency Contacts

Maximum **5 contacts** per user. At least **1 is always required** (cannot delete the last one).

### List
```
GET /api/v1/auth/emergency-contacts
```

### Add
```
POST /api/v1/auth/emergency-contacts
```
```json
{
  "name": "Anita Sharma",
  "relation": "Mother",
  "phone": "+919111111111",
  "email": "anita@example.com",
  "priority": 2
}
```
- If `priority` omitted, auto-assigned as `existing_count + 1`

### Update
```
PUT /api/v1/auth/emergency-contacts/{contact_id}
```
All fields optional — send only what changes.

### Remove
```
DELETE /api/v1/auth/emergency-contacts/{contact_id}
```
Blocked if it is the only active contact.

---

## 10. User Profile

### Lightweight (fast)
```
GET /api/v1/auth/me
```
Returns core user fields only.

### Full profile
```
GET /api/v1/auth/profile
```

Returns:
- Full user object including `is_phone_verified`, `is_email_verified`
- All active emergency contacts sorted by priority
- Traveler profile preferences
- `profile_completion_pct` — integer 0–100

**Completion score is calculated from:**

| Field | Points |
|---|---|
| name, email, phone, age, country | 1 each |
| gender, nationality, preferred_language | 1 each |
| is_phone_verified | 1 |
| is_email_verified | 1 |
| At least 1 emergency contact | 1 |
| Traveler profile exists | 1 |
| medical_info filled | 1 |
| interests filled | 1 |

### Update profile
```
PUT /api/v1/auth/profile
```
```json
{
  "name": "Priya S Sharma",
  "age": 29,
  "gender": "Female",
  "traveler_profile": {
    "travel_style": "mid-range",
    "interests": ["beaches", "temples"]
  }
}
```

> **Phone number changes require OTP.** Use `POST /auth/send-otp` with `otp_type: "phone_change"` and `new_phone`, then `POST /auth/verify-otp` to apply the change. Direct phone update via this endpoint is blocked.

---

## 11. Account Lifecycle

### Deactivate (Soft Delete)

```
POST /api/v1/auth/deactivate
Authorization: Bearer <access_token>
```

```json
{
  "password": "YourPassword@123",
  "reason": "Taking a travel break"
}
```

- Sets `is_active = false`
- All sessions immediately invalidated
- Account can be reactivated by contacting support
- Audit log: `account_deactivated`

---

### Permanently Delete (Hard Delete — Irreversible)

```
DELETE /api/v1/auth/account
Authorization: Bearer <access_token>
```

```json
{
  "password": "YourPassword@123",
  "confirm_text": "DELETE MY ACCOUNT"
}
```

- `confirm_text` must be **exactly** `"DELETE MY ACCOUNT"` — validated server-side
- All user data deleted: emergency contacts, traveler profile, sessions, OTP records
- Audit log entry written before deletion
- GDPR / IT Act 2000 compliant

---

## 12. Security Features Summary

| Feature | How it works |
|---|---|
| Password hashing | bcrypt with automatic salt via passlib |
| Password strength | Min 10 chars, must have uppercase + lowercase + digit + special char |
| Phone validation | E.164 regex on all inputs — users and emergency contacts |
| Login rate limiting | Max 5 failed attempts per 30 min per email (DB-backed counter) |
| Token revocation | JWT `jti` stored in `token_blocklist`, checked on every request |
| Refresh token rotation | Old refresh token revoked immediately on each refresh call |
| Session cap | Max 10 active sessions; oldest auto-deactivated when limit exceeded |
| OTP security | SHA-256 stored, 10-min expiry, 3-attempt max, 60-sec cooldown |
| Audit log | Every security action logged with IP + device |
| Email enumeration protection | Forgot-password always returns identical message |
| Google token verification | Verified against Google's public `tokeninfo` endpoint |
| Audience check | Google `aud` validated against `GOOGLE_CLIENT_ID` if set |

---

## 13. Background Cleanup Job

Runs automatically **every hour** in the background (started in `app/main.py` lifespan). Keeps the DB lean as tables grow.

| Table | What gets deleted |
|---|---|
| `token_blocklist` | Rows where `expires_at < now()` |
| `auth_sessions` | Inactive rows where `refresh_expires_at < now()` |
| `login_attempts` | Rows older than 90 days |
| `otp_records` | Rows where `expires_at < now() - 24 hours` |
| `password_reset_tokens` | Rows where `expires_at < now() - 24 hours` |

---

## 14. All Endpoints Reference

| Method | Path | Auth Required | Description |
|---|---|---|---|
| POST | `/auth/signup` | No | Register traveler, returns tokens + sends phone OTP |
| POST | `/auth/login` | No | Email + password login |
| POST | `/auth/google-login` | No | Google OAuth login |
| POST | `/auth/refresh` | No | Refresh access token using refresh token |
| POST | `/auth/send-otp` | Yes | Send OTP — phone verify / email verify / phone change |
| POST | `/auth/verify-otp` | Yes | Verify OTP code |
| POST | `/auth/forgot-password` | No | Request password reset token |
| POST | `/auth/reset-password` | No | Reset password with token |
| POST | `/auth/change-password` | Yes | Change password, invalidates other sessions |
| POST | `/auth/logout` | Yes | Logout current session or all sessions |
| GET | `/auth/me` | Yes | Lightweight current user info |
| GET | `/auth/profile` | Yes | Full profile + contacts + completion % |
| PUT | `/auth/profile` | Yes | Update profile and traveler preferences |
| GET | `/auth/sessions` | Yes | List all active sessions |
| DELETE | `/auth/sessions/{id}` | Yes | Revoke a specific session remotely |
| GET | `/auth/emergency-contacts` | Yes | List all emergency contacts |
| POST | `/auth/emergency-contacts` | Yes | Add a new emergency contact |
| PUT | `/auth/emergency-contacts/{id}` | Yes | Update an emergency contact |
| DELETE | `/auth/emergency-contacts/{id}` | Yes | Remove an emergency contact |
| POST | `/auth/deactivate` | Yes | Soft-deactivate account |
| DELETE | `/auth/account` | Yes | Permanently delete account |

**Total: 21 endpoints**

---

## 15. Configuration Variables

All set in `.env` file (or passed as environment variables in Docker/deployment):

| Variable | Default | Description |
|---|---|---|
| `SECRET_KEY` | *(must set)* | JWT signing secret — change before production |
| `ALGORITHM` | `HS256` | JWT algorithm |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | Access token lifetime |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `7` | Refresh token lifetime |
| `PASSWORD_RESET_TOKEN_EXPIRE_MINUTES` | `30` | Reset link lifetime |
| `PASSWORD_MIN_LENGTH` | `10` | Minimum password length |
| `MAX_FAILED_LOGIN_ATTEMPTS` | `5` | Failures before rate limit triggers |
| `LOGIN_LOCK_MINUTES` | `30` | Rate limit window |
| `OTP_EXPIRE_MINUTES` | `10` | OTP validity window |
| `OTP_MAX_ATTEMPTS` | `3` | Wrong guesses before OTP is locked |
| `OTP_COOLDOWN_SECONDS` | `60` | Min gap between OTP requests |
| `MAX_ACTIVE_SESSIONS_PER_USER` | `10` | Sessions before oldest is killed |
| `MAX_EMERGENCY_CONTACTS` | `5` | Per-user maximum contacts |
| `GOOGLE_CLIENT_ID` | None | Required for Google audience validation |
| `TWILIO_ACCOUNT_SID` | None | Twilio account ID for SMS OTP |
| `TWILIO_AUTH_TOKEN` | None | Twilio auth token for SMS OTP |
| `TWILIO_PHONE_NUMBER` | None | Sender phone number for SMS |
| `AWS_ACCESS_KEY_ID` | None | AWS credentials for SES email |
| `AWS_SECRET_ACCESS_KEY` | None | AWS credentials for SES email |
| `AWS_REGION` | `us-east-1` | AWS region for SES |
| `ENVIRONMENT` | `development` | Set to `production` to hide `dev_otp` in responses |

---

## 16. Alembic Migration Chain

```
c6f339210bcc  ──►  8f1d9f2f4e3a  ──►  3a7c1e9f5b82  (HEAD)
   Initial          Auth + sessions     OTP + audit logs
                                        + verification flags
```

Apply all migrations:
```bash
alembic upgrade head
```
