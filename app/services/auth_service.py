from datetime import datetime, timedelta, timezone
import uuid
import httpx
from sqlalchemy.orm import Session
from fastapi import HTTPException, status
from ..models.user import (
    User,
    Tourist,
    UserEmergencyContact,
    TravelerProfile,
    AuthSession,
    LoginAttempt,
    PasswordResetToken,
    TokenBlocklist,
    OTPRecord,
    AuthAuditLog,
)
from ..schemas.user import (
    UserCreate,
    UserLogin,
    GoogleLoginRequest,
    GoogleOnboardingData,
    RefreshTokenRequest,
    ForgotPasswordRequest,
    ResetPasswordRequest,
    ChangePasswordRequest,
    UserProfileUpdate,
    SendOTPRequest,
    VerifyOTPRequest,
    EmergencyContactCreate,
    EmergencyContactUpdate,
    DeactivateAccountRequest,
    DeleteAccountRequest,
)
from ..core.security import (
    verify_password,
    get_password_hash,
    create_access_token,
    create_refresh_token,
    verify_token,
    hash_token,
    generate_secure_token,
    generate_otp,
    hash_otp,
)
from ..core.config import settings


class AuthService:
    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _serialize_interests(self, interests: list[str]) -> str:
        return ",".join(i.strip() for i in interests if i and i.strip())

    def _parse_interests(self, interests: str | None) -> list[str]:
        if not interests:
            return []
        return [i.strip() for i in interests.split(",") if i.strip()]

    def _upsert_traveler_profile(self, user_id: int, profile_data):
        if profile_data is None:
            return None
        db_p = self.db.query(TravelerProfile).filter(TravelerProfile.user_id == user_id).first()
        if not db_p:
            db_p = TravelerProfile(user_id=user_id)
            self.db.add(db_p)
        db_p.traveler_type = profile_data.traveler_type
        db_p.travel_style = profile_data.travel_style
        db_p.travel_frequency = profile_data.travel_frequency
        db_p.preferred_trip_duration = profile_data.preferred_trip_duration
        db_p.trip_planning_style = profile_data.trip_planning_style
        db_p.interests = self._serialize_interests(profile_data.interests)
        db_p.preferred_climate = profile_data.preferred_climate
        db_p.place_preference = profile_data.place_preference
        db_p.transport_preference = profile_data.transport_preference
        db_p.has_driving_license = profile_data.has_driving_license
        db_p.medical_info = profile_data.medical_info
        db_p.biggest_concern = profile_data.biggest_concern
        db_p.live_location_sharing = profile_data.live_location_sharing
        db_p.sos_alerts_enabled = profile_data.sos_alerts_enabled
        return db_p

    def _enforce_login_rate_limit(self, email: str):
        threshold = datetime.now(timezone.utc) - timedelta(minutes=settings.LOGIN_LOCK_MINUTES)
        failed_count = (
            self.db.query(LoginAttempt)
            .filter(
                LoginAttempt.email == email,
                LoginAttempt.success.is_(False),
                LoginAttempt.created_at >= threshold,
            )
            .count()
        )
        if failed_count >= settings.MAX_FAILED_LOGIN_ATTEMPTS:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts. Try again later.",
            )

    def _record_login_attempt(
        self,
        email: str,
        user_id: int | None,
        success: bool,
        ip_address: str | None = None,
        device_id: str | None = None,
        reason: str | None = None,
    ):
        self.db.add(
            LoginAttempt(
                email=email,
                user_id=user_id,
                success=success,
                ip_address=ip_address,
                device_id=device_id,
                reason=reason,
            )
        )
        self.db.commit()

    def _audit(
        self,
        user_id: int,
        event_type: str,
        ip_address: str | None = None,
        device_id: str | None = None,
        extra: dict | None = None,
    ):
        self.db.add(
            AuthAuditLog(
                user_id=user_id,
                event_type=event_type,
                ip_address=ip_address,
                device_id=device_id,
                extra=extra,
            )
        )

    def _issue_auth_tokens(self, user: User, remember_device: bool, device_ctx) -> dict:
        now = datetime.now(timezone.utc)
        access_expires_in = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
        refresh_days = 30 if remember_device else settings.REFRESH_TOKEN_EXPIRE_DAYS
        refresh_expires_in = refresh_days * 24 * 60 * 60
        session_id = str(uuid.uuid4())

        access_token = create_access_token(
            data={"sub": user.email, "user_id": user.id, "sid": session_id},
            expires_delta=timedelta(seconds=access_expires_in),
        )
        refresh_token = create_refresh_token(
            data={"sub": user.email, "user_id": user.id, "sid": session_id},
            expires_delta=timedelta(seconds=refresh_expires_in),
        )

        # Enforce max sessions per user — deactivate oldest excess sessions
        active_sessions = (
            self.db.query(AuthSession)
            .filter(AuthSession.user_id == user.id, AuthSession.is_active.is_(True))
            .order_by(AuthSession.created_at.asc())
            .all()
        )
        if len(active_sessions) >= settings.MAX_ACTIVE_SESSIONS_PER_USER:
            for old in active_sessions[: len(active_sessions) - settings.MAX_ACTIVE_SESSIONS_PER_USER + 1]:
                old.is_active = False

        self.db.add(
            AuthSession(
                user_id=user.id,
                session_id=session_id,
                device_id=device_ctx.device_id if device_ctx else None,
                device_name=device_ctx.device_name if device_ctx else None,
                device_platform=device_ctx.device_platform if device_ctx else None,
                app_version=device_ctx.app_version if device_ctx else None,
                refresh_token_hash=hash_token(refresh_token),
                refresh_expires_at=now + timedelta(seconds=refresh_expires_in),
                last_used_at=now,
                is_active=True,
            )
        )
        self.db.commit()

        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
            "access_token_expires_in": access_expires_in,
            "refresh_token_expires_in": refresh_expires_in,
            "session_id": session_id,
            "user": user,
        }

    def _verify_google_id_token(self, google_id_token: str) -> dict:
        try:
            response = httpx.get(
                "https://oauth2.googleapis.com/tokeninfo",
                params={"id_token": google_id_token},
                timeout=10.0,
            )
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Unable to verify Google token",
            )
        if response.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid Google token",
            )
        payload = response.json()
        if settings.GOOGLE_CLIENT_ID and payload.get("aud") != settings.GOOGLE_CLIENT_ID:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Google token audience mismatch",
            )
        return payload

    # ------------------------------------------------------------------
    # OTP helpers
    # ------------------------------------------------------------------

    def _send_otp_sms(self, phone: str, otp: str, purpose: str):
        """Send OTP via Twilio. Falls back to console in development."""
        if settings.TWILIO_ACCOUNT_SID and settings.TWILIO_AUTH_TOKEN:
            try:
                from twilio.rest import Client
                client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
                client.messages.create(
                    body=f"[SafeTravels] Your OTP for {purpose} is {otp}. Valid for {settings.OTP_EXPIRE_MINUTES} minutes. Do not share.",
                    from_=settings.TWILIO_PHONE_NUMBER,
                    to=phone,
                )
            except Exception:
                pass  # Silently fail; OTP is returned in dev mode below
        # Always log to console in non-production for debugging
        if settings.ENVIRONMENT != "production":
            print(f"[DEV OTP] phone={phone} purpose={purpose} otp={otp}")

    def _create_otp_record(self, identifier: str, otp_type: str, otp: str) -> OTPRecord:
        """Invalidate any prior pending OTPs for this identifier+type, then create a new one."""
        now = datetime.now(timezone.utc)

        # Enforce cooldown: reject if a fresh OTP was issued within the cooldown window
        cooldown_threshold = now - timedelta(seconds=settings.OTP_COOLDOWN_SECONDS)
        recent = (
            self.db.query(OTPRecord)
            .filter(
                OTPRecord.identifier == identifier,
                OTPRecord.otp_type == otp_type,
                OTPRecord.verified_at.is_(None),
                OTPRecord.created_at >= cooldown_threshold,
            )
            .first()
        )
        if recent:
            remaining = int(
                (recent.created_at.replace(tzinfo=timezone.utc) + timedelta(seconds=settings.OTP_COOLDOWN_SECONDS) - now).total_seconds()
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Please wait {remaining}s before requesting another OTP.",
            )

        record = OTPRecord(
            identifier=identifier,
            otp_type=otp_type,
            otp_hash=hash_otp(otp),
            attempts=0,
            expires_at=now + timedelta(minutes=settings.OTP_EXPIRE_MINUTES),
        )
        self.db.add(record)
        self.db.commit()
        self.db.refresh(record)
        return record

    def _verify_otp_record(self, identifier: str, otp_type: str, otp_code: str) -> OTPRecord:
        """Find a valid OTP record and verify the code. Increments attempts counter."""
        record = (
            self.db.query(OTPRecord)
            .filter(
                OTPRecord.identifier == identifier,
                OTPRecord.otp_type == otp_type,
                OTPRecord.verified_at.is_(None),
                OTPRecord.expires_at > datetime.now(timezone.utc),
            )
            .order_by(OTPRecord.created_at.desc())
            .first()
        )

        if not record:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No active OTP found. Please request a new one.",
            )

        if record.attempts >= settings.OTP_MAX_ATTEMPTS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="OTP attempt limit exceeded. Please request a new one.",
            )

        record.attempts += 1
        self.db.commit()

        if record.otp_hash != hash_otp(otp_code):
            remaining = settings.OTP_MAX_ATTEMPTS - record.attempts
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Incorrect OTP. {remaining} attempt(s) remaining.",
            )

        record.verified_at = datetime.now(timezone.utc)
        self.db.commit()
        return record

    # ------------------------------------------------------------------
    # Profile completeness
    # ------------------------------------------------------------------

    def _profile_completion_pct(self, user: User) -> int:
        checks = [
            bool(user.name),
            bool(user.email),
            bool(user.phone_number),
            bool(user.age),
            bool(user.country),
            bool(user.gender),
            bool(user.nationality),
            bool(user.preferred_language),
            user.is_phone_verified,
            user.is_email_verified,
        ]
        emergency = (
            self.db.query(UserEmergencyContact)
            .filter(UserEmergencyContact.user_id == user.id, UserEmergencyContact.is_active.is_(True))
            .count()
        )
        checks.append(emergency > 0)

        profile = self.db.query(TravelerProfile).filter(TravelerProfile.user_id == user.id).first()
        checks.append(bool(profile))
        if profile:
            checks.append(bool(profile.medical_info))
            checks.append(bool(profile.interests))

        done = sum(1 for c in checks if c)
        return round(done / len(checks) * 100)

    # ------------------------------------------------------------------
    # Signup
    # ------------------------------------------------------------------

    def create_user(self, user_data: UserCreate, ip_address: str | None = None):
        if self.db.query(User).filter(User.email == user_data.email).first():
            raise HTTPException(status_code=400, detail="Email already registered")

        if self.db.query(User).filter(User.phone_number == user_data.phone_number).first():
            raise HTTPException(status_code=400, detail="Phone number already registered")

        try:
            hashed = get_password_hash(user_data.password)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        db_user = User(
            email=user_data.email,
            name=user_data.name,
            phone_number=user_data.phone_number,
            age=user_data.age,
            country=user_data.country,
            gender=user_data.gender,
            nationality=user_data.nationality,
            preferred_language=user_data.preferred_language,
            auth_provider="local",
            role="traveler",
            hashed_password=hashed,
            is_phone_verified=False,
            is_email_verified=False,
        )
        self.db.add(db_user)
        self.db.commit()
        self.db.refresh(db_user)

        self.db.add(
            Tourist(
                user_id=db_user.id,
                digital_id=f"DID-{str(uuid.uuid4())[:8].upper()}",
                kyc_status="pending",
                aadhaar_number=user_data.aadhaar_number,
                passport_number=user_data.passport_number,
            )
        )
        self.db.add(
            UserEmergencyContact(
                user_id=db_user.id,
                name=user_data.emergency_contact.name,
                relation=user_data.emergency_contact.relation,
                phone=user_data.emergency_contact.phone,
                email=user_data.emergency_contact.email,
                priority=1,
                is_active=True,
            )
        )
        self._upsert_traveler_profile(db_user.id, user_data.traveler_profile)
        self.db.commit()

        # Send phone OTP immediately after signup
        otp = generate_otp()
        self._create_otp_record(db_user.phone_number, "phone_verification", otp)
        self._send_otp_sms(db_user.phone_number, otp, "phone verification")

        self._audit(db_user.id, "signup", ip_address=ip_address)

        # Return tokens so the user doesn't need a separate /login call
        tokens = self._issue_auth_tokens(db_user, False, None)
        tokens["otp_sent"] = True
        tokens["message"] = "Account created. An OTP has been sent to your phone — verify to unlock SOS features."
        return tokens

    def _create_google_user(
        self, onboarding: GoogleOnboardingData, email: str, google_sub: str, fallback_name: str | None
    ) -> User:
        if self.db.query(User).filter(User.email == email).first():
            raise HTTPException(status_code=400, detail="Email already registered")
        if self.db.query(User).filter(User.phone_number == onboarding.phone_number).first():
            raise HTTPException(status_code=400, detail="Phone number already registered")

        db_user = User(
            email=email,
            name=onboarding.name or fallback_name or "Traveler",
            phone_number=onboarding.phone_number,
            age=onboarding.age,
            country=onboarding.country,
            gender=onboarding.gender,
            nationality=onboarding.nationality,
            preferred_language=onboarding.preferred_language,
            auth_provider="google",
            google_sub=google_sub,
            role="traveler",
            hashed_password=None,
            is_phone_verified=False,
            is_email_verified=True,  # Google verifies the email
        )
        self.db.add(db_user)
        self.db.commit()
        self.db.refresh(db_user)

        self.db.add(
            Tourist(
                user_id=db_user.id,
                digital_id=f"DID-{str(uuid.uuid4())[:8].upper()}",
                kyc_status="pending",
                aadhaar_number=onboarding.aadhaar_number,
                passport_number=onboarding.passport_number,
            )
        )
        self.db.add(
            UserEmergencyContact(
                user_id=db_user.id,
                name=onboarding.emergency_contact.name,
                relation=onboarding.emergency_contact.relation,
                phone=onboarding.emergency_contact.phone,
                email=onboarding.emergency_contact.email,
                priority=1,
                is_active=True,
            )
        )
        self._upsert_traveler_profile(db_user.id, onboarding.traveler_profile)
        self.db.commit()
        self.db.refresh(db_user)
        return db_user

    # ------------------------------------------------------------------
    # Login
    # ------------------------------------------------------------------

    def authenticate_user(self, login_data: UserLogin, ip_address: str | None = None):
        self._enforce_login_rate_limit(login_data.email)
        device_id = login_data.device.device_id if login_data.device else None

        user = self.db.query(User).filter(User.email == login_data.email).first()
        if not user or not verify_password(login_data.password, user.hashed_password):
            self._record_login_attempt(
                login_data.email, user.id if user else None, False, ip_address, device_id, "invalid_credentials"
            )
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password")

        if not user.is_active:
            self._record_login_attempt(login_data.email, user.id, False, ip_address, device_id, "inactive_user")
            raise HTTPException(status_code=400, detail="Account is deactivated")

        self._record_login_attempt(login_data.email, user.id, True, ip_address, device_id, "login_success")
        self._audit(user.id, "login", ip_address=ip_address, device_id=device_id)
        return self._issue_auth_tokens(user, login_data.remember_device, login_data.device)

    def authenticate_google_user(self, login_data: GoogleLoginRequest, ip_address: str | None = None):
        token_payload = self._verify_google_id_token(login_data.id_token)
        email = token_payload.get("email")
        google_sub = token_payload.get("sub")
        if not email or not google_sub:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incomplete Google identity payload")

        user = self.db.query(User).filter(
            (User.google_sub == google_sub) | (User.email == email)
        ).first()

        if not user:
            if not login_data.onboarding:
                raise HTTPException(status_code=400, detail="Onboarding details are required for first-time Google sign-in")
            if login_data.onboarding.email.lower() != email.lower():
                raise HTTPException(status_code=400, detail="Onboarding email must match Google account email")
            user = self._create_google_user(login_data.onboarding, email, google_sub, token_payload.get("name"))
            # Send phone OTP for new Google user
            otp = generate_otp()
            self._create_otp_record(user.phone_number, "phone_verification", otp)
            self._send_otp_sms(user.phone_number, otp, "phone verification")
        else:
            user.google_sub = user.google_sub or google_sub
            if user.auth_provider == "local":
                user.auth_provider = "google"
            if not user.is_email_verified:
                user.is_email_verified = True
            self.db.commit()

        self._record_login_attempt(email, user.id, True, ip_address,
                                   login_data.device.device_id if login_data.device else None, "google_login_success")
        self._audit(user.id, "login", ip_address=ip_address,
                    device_id=login_data.device.device_id if login_data.device else None,
                    extra={"provider": "google"})
        return self._issue_auth_tokens(user, login_data.remember_device, login_data.device)

    # ------------------------------------------------------------------
    # OTP — send / verify
    # ------------------------------------------------------------------

    def send_otp(self, user: User, request: SendOTPRequest) -> dict:
        if request.otp_type == "phone_verification":
            if user.is_phone_verified:
                raise HTTPException(status_code=400, detail="Phone is already verified")
            otp = generate_otp()
            self._create_otp_record(user.phone_number, "phone_verification", otp)
            self._send_otp_sms(user.phone_number, otp, "phone verification")
            resp = {"message": f"OTP sent to {user.phone_number}"}
            if settings.ENVIRONMENT != "production":
                resp["dev_otp"] = otp

        elif request.otp_type == "email_verification":
            if user.is_email_verified:
                raise HTTPException(status_code=400, detail="Email is already verified")
            otp = generate_otp()
            self._create_otp_record(user.email, "email_verification", otp)
            # TODO: send via AWS SES / SMTP — returns OTP in dev mode
            if settings.ENVIRONMENT != "production":
                resp = {"message": f"OTP sent to {user.email}", "dev_otp": otp}
            else:
                resp = {"message": f"OTP sent to {user.email}"}

        elif request.otp_type == "phone_change":
            if not request.new_phone:
                raise HTTPException(status_code=400, detail="new_phone is required for phone_change")
            if request.new_phone == user.phone_number:
                raise HTTPException(status_code=400, detail="New phone is the same as the current phone")
            if self.db.query(User).filter(User.phone_number == request.new_phone).first():
                raise HTTPException(status_code=400, detail="Phone number already registered to another account")
            otp = generate_otp()
            self._create_otp_record(request.new_phone, "phone_change", otp)
            self._send_otp_sms(request.new_phone, otp, "phone number change")
            resp = {"message": f"OTP sent to {request.new_phone}"}
            if settings.ENVIRONMENT != "production":
                resp["dev_otp"] = otp

        else:
            raise HTTPException(status_code=400, detail="Invalid otp_type")

        return resp

    def verify_otp(self, user: User, request: VerifyOTPRequest, ip_address: str | None = None) -> dict:
        if request.otp_type == "phone_verification":
            self._verify_otp_record(user.phone_number, "phone_verification", request.otp_code)
            user.is_phone_verified = True
            self.db.commit()
            self._audit(user.id, "phone_verified", ip_address=ip_address)
            return {"message": "Phone verified successfully. SOS features are now active."}

        elif request.otp_type == "email_verification":
            self._verify_otp_record(user.email, "email_verification", request.otp_code)
            user.is_email_verified = True
            self.db.commit()
            self._audit(user.id, "email_verified", ip_address=ip_address)
            return {"message": "Email verified successfully."}

        elif request.otp_type == "phone_change":
            if not request.new_phone:
                raise HTTPException(status_code=400, detail="new_phone is required for phone_change")
            self._verify_otp_record(request.new_phone, "phone_change", request.otp_code)
            old_phone = user.phone_number
            user.phone_number = request.new_phone
            user.is_phone_verified = True
            self.db.commit()
            self._audit(user.id, "phone_changed", ip_address=ip_address, extra={"old": old_phone, "new": request.new_phone})
            return {"message": "Phone number updated and verified."}

        else:
            raise HTTPException(status_code=400, detail="Invalid otp_type")

    # ------------------------------------------------------------------
    # Token refresh
    # ------------------------------------------------------------------

    def refresh_access_token(self, request_data: RefreshTokenRequest):
        payload = verify_token(request_data.refresh_token)
        if payload.get("type") != "refresh":
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token")

        jti = payload.get("jti")
        if jti and self.db.query(TokenBlocklist).filter(TokenBlocklist.jti == jti).first():
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token has been revoked")

        session_id = payload.get("sid")
        user_id = payload.get("user_id")
        session = (
            self.db.query(AuthSession)
            .filter(
                AuthSession.session_id == session_id,
                AuthSession.user_id == user_id,
                AuthSession.is_active.is_(True),
            )
            .first()
        )
        if not session:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session is not active")

        if hash_token(request_data.refresh_token) != session.refresh_token_hash:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token mismatch")

        user = self.db.query(User).filter(User.id == user_id).first()
        if not user or not user.is_active:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User is inactive")

        now = datetime.now(timezone.utc)
        new_access = create_access_token(
            data={"sub": user.email, "user_id": user.id, "sid": session.session_id},
            expires_delta=timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
        )
        new_refresh = create_refresh_token(
            data={"sub": user.email, "user_id": user.id, "sid": session.session_id},
            expires_delta=timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        )

        old_exp = payload.get("exp")
        if jti and old_exp:
            self.db.add(TokenBlocklist(
                user_id=user.id,
                jti=jti,
                token_type="refresh",
                expires_at=datetime.fromtimestamp(old_exp, tz=timezone.utc),
            ))

        session.refresh_token_hash = hash_token(new_refresh)
        session.refresh_expires_at = now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
        session.last_used_at = now
        self.db.commit()

        return {
            "access_token": new_access,
            "refresh_token": new_refresh,
            "token_type": "bearer",
            "access_token_expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            "refresh_token_expires_in": settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
            "session_id": session.session_id,
            "user": user,
        }

    # ------------------------------------------------------------------
    # Password management
    # ------------------------------------------------------------------

    def request_password_reset(self, request_data: ForgotPasswordRequest):
        user = self.get_user_by_email(request_data.email)
        if not user:
            return {"message": "If the email is registered, reset instructions have been sent."}

        raw_token = generate_secure_token()
        self.db.add(PasswordResetToken(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=settings.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES),
        ))
        self.db.commit()

        resp = {"message": "If the email is registered, reset instructions have been sent."}
        if settings.ENVIRONMENT == "development":
            resp["reset_token"] = raw_token
        return resp

    def reset_password(self, request_data: ResetPasswordRequest):
        record = (
            self.db.query(PasswordResetToken)
            .filter(
                PasswordResetToken.token_hash == hash_token(request_data.token),
                PasswordResetToken.used_at.is_(None),
                PasswordResetToken.expires_at > datetime.now(timezone.utc),
            )
            .first()
        )
        if not record:
            raise HTTPException(status_code=400, detail="Invalid or expired reset token")

        user = self.db.query(User).filter(User.id == record.user_id).first()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")

        try:
            user.hashed_password = get_password_hash(request_data.new_password)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        if user.auth_provider == "google":
            user.auth_provider = "local"
        record.used_at = datetime.now(timezone.utc)
        # Invalidate all sessions — security reset
        self.db.query(AuthSession).filter(AuthSession.user_id == user.id).update({"is_active": False})
        self._audit(user.id, "password_changed", extra={"via": "reset"})
        self.db.commit()
        return {"message": "Password has been reset. Please log in again."}

    def change_password(self, user_id: int, request_data: ChangePasswordRequest, current_session_id: str | None = None):
        user = self.db.query(User).filter(User.id == user_id).first()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        if not verify_password(request_data.current_password, user.hashed_password):
            raise HTTPException(status_code=400, detail="Current password is incorrect")

        try:
            user.hashed_password = get_password_hash(request_data.new_password)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        # Invalidate all OTHER sessions; keep the current one alive
        query = self.db.query(AuthSession).filter(AuthSession.user_id == user.id)
        if current_session_id:
            query = query.filter(AuthSession.session_id != current_session_id)
        query.update({"is_active": False})

        self._audit(user.id, "password_changed", extra={"via": "change"})
        self.db.commit()
        return {"message": "Password updated. Other sessions have been signed out."}

    # ------------------------------------------------------------------
    # Logout
    # ------------------------------------------------------------------

    def logout(self, user_id: int, token_payload: dict, logout_all_devices: bool = False):
        jti = token_payload.get("jti")
        exp = token_payload.get("exp")
        sid = token_payload.get("sid")

        if jti and exp:
            self.db.add(TokenBlocklist(
                user_id=user_id,
                jti=jti,
                token_type="access",
                expires_at=datetime.fromtimestamp(exp, tz=timezone.utc),
            ))

        if logout_all_devices:
            self.db.query(AuthSession).filter(AuthSession.user_id == user_id).update({"is_active": False})
        elif sid:
            self.db.query(AuthSession).filter(
                AuthSession.user_id == user_id, AuthSession.session_id == sid
            ).update({"is_active": False})

        self._audit(user_id, "logout", extra={"all_devices": logout_all_devices})
        self.db.commit()
        return {"message": "Logged out successfully"}

    # ------------------------------------------------------------------
    # Session management
    # ------------------------------------------------------------------

    def get_active_sessions(self, user_id: int) -> list:
        return (
            self.db.query(AuthSession)
            .filter(AuthSession.user_id == user_id, AuthSession.is_active.is_(True))
            .order_by(AuthSession.last_used_at.desc())
            .all()
        )

    def revoke_session(self, user_id: int, session_id: str, current_session_id: str | None, ip_address: str | None = None):
        if session_id == current_session_id:
            raise HTTPException(status_code=400, detail="Use /logout to end your current session")
        session = (
            self.db.query(AuthSession)
            .filter(
                AuthSession.user_id == user_id,
                AuthSession.session_id == session_id,
                AuthSession.is_active.is_(True),
            )
            .first()
        )
        if not session:
            raise HTTPException(status_code=404, detail="Active session not found")
        session.is_active = False
        self._audit(user_id, "session_revoked", ip_address=ip_address, extra={"revoked_session": session_id})
        self.db.commit()
        return {"message": "Session revoked successfully"}

    # ------------------------------------------------------------------
    # Emergency contacts
    # ------------------------------------------------------------------

    def get_emergency_contacts(self, user_id: int) -> list:
        return (
            self.db.query(UserEmergencyContact)
            .filter(UserEmergencyContact.user_id == user_id, UserEmergencyContact.is_active.is_(True))
            .order_by(UserEmergencyContact.priority.asc())
            .all()
        )

    def add_emergency_contact(self, user_id: int, data: EmergencyContactCreate) -> UserEmergencyContact:
        active_count = (
            self.db.query(UserEmergencyContact)
            .filter(UserEmergencyContact.user_id == user_id, UserEmergencyContact.is_active.is_(True))
            .count()
        )
        if active_count >= settings.MAX_EMERGENCY_CONTACTS:
            raise HTTPException(
                status_code=400,
                detail=f"Maximum {settings.MAX_EMERGENCY_CONTACTS} emergency contacts allowed.",
            )

        # Auto-assign priority if not specified
        if data.priority is None:
            data.priority = active_count + 1

        contact = UserEmergencyContact(
            user_id=user_id,
            name=data.name,
            relation=data.relation,
            phone=data.phone,
            email=data.email,
            priority=data.priority,
            is_active=True,
        )
        self.db.add(contact)
        self._audit(user_id, "emergency_contact_added", extra={"phone": data.phone})
        self.db.commit()
        self.db.refresh(contact)
        return contact

    def update_emergency_contact(self, user_id: int, contact_id: int, data: EmergencyContactUpdate) -> UserEmergencyContact:
        contact = (
            self.db.query(UserEmergencyContact)
            .filter(
                UserEmergencyContact.id == contact_id,
                UserEmergencyContact.user_id == user_id,
                UserEmergencyContact.is_active.is_(True),
            )
            .first()
        )
        if not contact:
            raise HTTPException(status_code=404, detail="Emergency contact not found")

        if data.name is not None:
            contact.name = data.name
        if data.relation is not None:
            contact.relation = data.relation
        if data.phone is not None:
            contact.phone = data.phone
        if data.email is not None:
            contact.email = data.email
        if data.priority is not None:
            contact.priority = data.priority

        self.db.commit()
        self.db.refresh(contact)
        return contact

    def delete_emergency_contact(self, user_id: int, contact_id: int):
        active_count = (
            self.db.query(UserEmergencyContact)
            .filter(UserEmergencyContact.user_id == user_id, UserEmergencyContact.is_active.is_(True))
            .count()
        )
        if active_count <= 1:
            raise HTTPException(status_code=400, detail="At least one emergency contact is required")

        contact = (
            self.db.query(UserEmergencyContact)
            .filter(
                UserEmergencyContact.id == contact_id,
                UserEmergencyContact.user_id == user_id,
                UserEmergencyContact.is_active.is_(True),
            )
            .first()
        )
        if not contact:
            raise HTTPException(status_code=404, detail="Emergency contact not found")

        contact.is_active = False
        self.db.commit()
        return {"message": "Emergency contact removed"}

    # ------------------------------------------------------------------
    # Profile
    # ------------------------------------------------------------------

    def get_user_by_email(self, email: str):
        return self.db.query(User).filter(User.email == email).first()

    def get_user_profile(self, user_id: int):
        user = self.db.query(User).filter(User.id == user_id).first()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")

        contacts = (
            self.db.query(UserEmergencyContact)
            .filter(UserEmergencyContact.user_id == user_id, UserEmergencyContact.is_active.is_(True))
            .order_by(UserEmergencyContact.priority.asc())
            .all()
        )

        tp = self.db.query(TravelerProfile).filter(TravelerProfile.user_id == user_id).first()
        tp_payload = None
        if tp:
            tp_payload = {
                "traveler_type": tp.traveler_type,
                "travel_style": tp.travel_style,
                "travel_frequency": tp.travel_frequency,
                "preferred_trip_duration": tp.preferred_trip_duration,
                "trip_planning_style": tp.trip_planning_style,
                "interests": self._parse_interests(tp.interests),
                "preferred_climate": tp.preferred_climate,
                "place_preference": tp.place_preference,
                "transport_preference": tp.transport_preference,
                "has_driving_license": tp.has_driving_license,
                "medical_info": tp.medical_info,
                "biggest_concern": tp.biggest_concern,
                "live_location_sharing": tp.live_location_sharing,
                "sos_alerts_enabled": tp.sos_alerts_enabled,
            }

        return {
            "user": user,
            "emergency_contacts": contacts,
            "traveler_profile": tp_payload,
            "profile_completion_pct": self._profile_completion_pct(user),
        }

    def update_user_profile(self, user_id: int, update_data: UserProfileUpdate):
        user = self.db.query(User).filter(User.id == user_id).first()
        if not user:
            raise HTTPException(status_code=404, detail="User not found")

        if update_data.name is not None:
            user.name = update_data.name
        if update_data.age is not None:
            user.age = update_data.age
        if update_data.country is not None:
            user.country = update_data.country
        if update_data.gender is not None:
            user.gender = update_data.gender
        if update_data.nationality is not None:
            user.nationality = update_data.nationality
        if update_data.preferred_language is not None:
            user.preferred_language = update_data.preferred_language

        self._upsert_traveler_profile(user_id, update_data.traveler_profile)
        self.db.commit()
        return self.get_user_profile(user_id)

    # ------------------------------------------------------------------
    # Account deactivation / deletion
    # ------------------------------------------------------------------

    def deactivate_account(self, user: User, request: DeactivateAccountRequest, ip_address: str | None = None):
        if user.auth_provider == "local" and not verify_password(request.password, user.hashed_password):
            raise HTTPException(status_code=400, detail="Incorrect password")

        user.is_active = False
        self.db.query(AuthSession).filter(AuthSession.user_id == user.id).update({"is_active": False})
        self._audit(user.id, "account_deactivated", ip_address=ip_address, extra={"reason": request.reason})
        self.db.commit()
        return {"message": "Account deactivated. Contact support to reactivate."}

    def delete_account(self, user: User, request: DeleteAccountRequest, ip_address: str | None = None):
        if user.auth_provider == "local" and not verify_password(request.password, user.hashed_password):
            raise HTTPException(status_code=400, detail="Incorrect password")

        user_id = user.id
        self._audit(user_id, "account_deleted", ip_address=ip_address)
        self.db.commit()

        # Cascade deletes handled by SQLAlchemy relationships
        self.db.delete(user)
        self.db.commit()
        return {"message": "Account permanently deleted. We're sorry to see you go."}

    # ------------------------------------------------------------------
    # DB cleanup (called periodically from main.py lifespan)
    # ------------------------------------------------------------------

    def cleanup_expired_records(self) -> dict:
        now = datetime.now(timezone.utc)

        deleted_blocklist = (
            self.db.query(TokenBlocklist)
            .filter(TokenBlocklist.expires_at < now)
            .delete(synchronize_session=False)
        )
        deleted_sessions = (
            self.db.query(AuthSession)
            .filter(AuthSession.is_active.is_(False), AuthSession.refresh_expires_at < now)
            .delete(synchronize_session=False)
        )
        login_cutoff = now - timedelta(days=90)
        deleted_attempts = (
            self.db.query(LoginAttempt)
            .filter(LoginAttempt.created_at < login_cutoff)
            .delete(synchronize_session=False)
        )
        otp_cutoff = now - timedelta(hours=24)
        deleted_otps = (
            self.db.query(OTPRecord)
            .filter(OTPRecord.expires_at < otp_cutoff)
            .delete(synchronize_session=False)
        )
        reset_cutoff = now - timedelta(days=1)
        deleted_resets = (
            self.db.query(PasswordResetToken)
            .filter(PasswordResetToken.expires_at < reset_cutoff)
            .delete(synchronize_session=False)
        )

        self.db.commit()
        return {
            "token_blocklist": deleted_blocklist,
            "inactive_sessions": deleted_sessions,
            "old_login_attempts": deleted_attempts,
            "expired_otps": deleted_otps,
            "expired_reset_tokens": deleted_resets,
        }
