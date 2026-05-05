import re
from datetime import datetime
from pydantic import BaseModel, EmailStr, Field, field_validator
from typing import Optional, List

# ---------------------------------------------------------------------------
# Phone validation
# ---------------------------------------------------------------------------
_E164_RE = re.compile(r"^\+[1-9]\d{6,14}$")


def _validate_phone(v: str) -> str:
    if not _E164_RE.match(v):
        raise ValueError(
            "Phone must be in E.164 format: + followed by 7–15 digits (e.g. +919876543210)"
        )
    return v


# ---------------------------------------------------------------------------
# Emergency contact
# ---------------------------------------------------------------------------
class SignupEmergencyContact(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    relation: str = Field(min_length=2, max_length=50)
    phone: str
    email: Optional[EmailStr] = None

    @field_validator("phone")
    @classmethod
    def phone_e164(cls, v: str) -> str:
        return _validate_phone(v)


class EmergencyContactCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    relation: str = Field(min_length=2, max_length=50)
    phone: str
    email: Optional[EmailStr] = None
    priority: Optional[int] = Field(default=None, ge=1, le=5)

    @field_validator("phone")
    @classmethod
    def phone_e164(cls, v: str) -> str:
        return _validate_phone(v)


class EmergencyContactUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    relation: Optional[str] = Field(default=None, min_length=2, max_length=50)
    phone: Optional[str] = None
    email: Optional[EmailStr] = None
    priority: Optional[int] = Field(default=None, ge=1, le=5)

    @field_validator("phone")
    @classmethod
    def phone_e164(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        return _validate_phone(v)


class EmergencyContactRead(BaseModel):
    id: int
    name: str
    relation: str
    phone: str
    email: Optional[str] = None
    priority: int
    is_active: bool

    class Config:
        from_attributes = True


# ---------------------------------------------------------------------------
# Traveler profile
# ---------------------------------------------------------------------------
class TravelerProfileInput(BaseModel):
    traveler_type: Optional[str] = None       # solo | group | family | couple
    travel_style: Optional[str] = None        # budget | mid-range | luxury
    travel_frequency: Optional[str] = None    # rarely | occasionally | frequently
    preferred_trip_duration: Optional[str] = None
    trip_planning_style: Optional[str] = None  # planned | spontaneous
    interests: List[str] = Field(default_factory=list)
    preferred_climate: Optional[str] = None
    place_preference: Optional[str] = None    # crowded | peaceful
    transport_preference: Optional[str] = None
    has_driving_license: Optional[bool] = None
    medical_info: Optional[str] = None
    biggest_concern: Optional[str] = None
    live_location_sharing: bool = True
    sos_alerts_enabled: bool = True


class TravelerProfileRead(BaseModel):
    traveler_type: Optional[str] = None
    travel_style: Optional[str] = None
    travel_frequency: Optional[str] = None
    preferred_trip_duration: Optional[str] = None
    trip_planning_style: Optional[str] = None
    interests: List[str] = Field(default_factory=list)
    preferred_climate: Optional[str] = None
    place_preference: Optional[str] = None
    transport_preference: Optional[str] = None
    has_driving_license: Optional[bool] = None
    medical_info: Optional[str] = None
    biggest_concern: Optional[str] = None
    live_location_sharing: bool = True
    sos_alerts_enabled: bool = True


# ---------------------------------------------------------------------------
# User base & creation
# ---------------------------------------------------------------------------
class UserBase(BaseModel):
    email: EmailStr
    name: str = Field(min_length=2, max_length=100)
    phone_number: str
    age: int = Field(ge=13, le=100)
    country: str = Field(min_length=2, max_length=100)
    gender: Optional[str] = None
    nationality: Optional[str] = None
    preferred_language: Optional[str] = None

    @field_validator("phone_number")
    @classmethod
    def phone_e164(cls, v: str) -> str:
        return _validate_phone(v)


class UserCreate(UserBase):
    password: str = Field(min_length=10, max_length=72)
    emergency_contact: SignupEmergencyContact
    traveler_profile: Optional[TravelerProfileInput] = None
    aadhaar_number: Optional[str] = None
    passport_number: Optional[str] = None

    @field_validator("password")
    @classmethod
    def password_byte_length(cls, v: str) -> str:
        if len(v.encode("utf-8")) > 72:
            raise ValueError("Password cannot exceed 72 bytes (avoid special Unicode characters)")
        if len(v) < 10:
            raise ValueError("Password must be at least 10 characters")
        return v

    @field_validator("aadhaar_number")
    @classmethod
    def aadhaar_12_digits(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not re.fullmatch(r"\d{12}", v):
            raise ValueError("Aadhaar number must be exactly 12 digits")
        return v


# ---------------------------------------------------------------------------
# Google OAuth
# ---------------------------------------------------------------------------
class GoogleOnboardingData(UserBase):
    emergency_contact: SignupEmergencyContact
    traveler_profile: Optional[TravelerProfileInput] = None
    aadhaar_number: Optional[str] = None
    passport_number: Optional[str] = None

    @field_validator("aadhaar_number")
    @classmethod
    def aadhaar_12_digits(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not re.fullmatch(r"\d{12}", v):
            raise ValueError("Aadhaar number must be exactly 12 digits")
        return v


# ---------------------------------------------------------------------------
# Device context
# ---------------------------------------------------------------------------
class DeviceContext(BaseModel):
    device_id: Optional[str] = None
    device_name: Optional[str] = None
    device_platform: Optional[str] = None
    app_version: Optional[str] = None


# ---------------------------------------------------------------------------
# Login / auth requests
# ---------------------------------------------------------------------------
class UserLogin(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=72)
    remember_device: bool = False
    device: Optional[DeviceContext] = None

    @field_validator("password")
    @classmethod
    def password_byte_length(cls, v: str) -> str:
        if len(v.encode("utf-8")) > 72:
            raise ValueError("Password cannot exceed 72 bytes (avoid special Unicode characters)")
        return v


class GoogleLoginRequest(BaseModel):
    id_token: str
    remember_device: bool = False
    device: Optional[DeviceContext] = None
    onboarding: Optional[GoogleOnboardingData] = None


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str = Field(min_length=10, max_length=72)

    @field_validator("new_password")
    @classmethod
    def password_byte_length(cls, v: str) -> str:
        if len(v.encode("utf-8")) > 72:
            raise ValueError("Password cannot exceed 72 bytes (avoid special Unicode characters)")
        return v


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=72)
    new_password: str = Field(min_length=10, max_length=72)

    @field_validator("current_password", "new_password")
    @classmethod
    def password_byte_length(cls, v: str) -> str:
        if len(v.encode("utf-8")) > 72:
            raise ValueError("Password cannot exceed 72 bytes (avoid special Unicode characters)")
        return v


class RefreshTokenRequest(BaseModel):
    refresh_token: str


class LogoutRequest(BaseModel):
    logout_all_devices: bool = False


# ---------------------------------------------------------------------------
# OTP
# ---------------------------------------------------------------------------
class SendOTPRequest(BaseModel):
    otp_type: str = Field(
        description="phone_verification | email_verification | phone_change"
    )
    # Required only for phone_change to specify the new phone number
    new_phone: Optional[str] = None

    @field_validator("new_phone")
    @classmethod
    def phone_e164(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        return _validate_phone(v)


class VerifyOTPRequest(BaseModel):
    otp_type: str
    otp_code: str = Field(min_length=6, max_length=6)
    # Required only for phone_change
    new_phone: Optional[str] = None

    @field_validator("new_phone")
    @classmethod
    def phone_e164(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        return _validate_phone(v)


# ---------------------------------------------------------------------------
# Session management
# ---------------------------------------------------------------------------
class SessionRead(BaseModel):
    session_id: str
    device_id: Optional[str] = None
    device_name: Optional[str] = None
    device_platform: Optional[str] = None
    app_version: Optional[str] = None
    last_used_at: Optional[datetime] = None
    created_at: datetime

    class Config:
        from_attributes = True


# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------
class User(UserBase):
    id: int
    auth_provider: str
    is_active: bool
    is_phone_verified: bool
    is_email_verified: bool
    created_at: datetime

    class Config:
        from_attributes = True


class Token(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str
    access_token_expires_in: int
    refresh_token_expires_in: int
    session_id: str
    user: User


class TouristProfile(BaseModel):
    id: int
    digital_id: str
    kyc_status: str
    safety_score: float
    phone_number: Optional[str] = None

    class Config:
        from_attributes = True


class TouristUpdate(BaseModel):
    safety_score: Optional[float] = None
    phone_number: Optional[str] = None


class UserProfileResponse(BaseModel):
    user: User
    emergency_contacts: List[EmergencyContactRead] = Field(default_factory=list)
    traveler_profile: Optional[TravelerProfileRead] = None
    profile_completion_pct: int = 0


# Keep old alias for backwards compatibility with tourist.py
UserEmergencyContactRead = EmergencyContactRead


# ---------------------------------------------------------------------------
# Profile update
# ---------------------------------------------------------------------------
class UserProfileUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    age: Optional[int] = Field(default=None, ge=13, le=100)
    country: Optional[str] = Field(default=None, min_length=2, max_length=100)
    gender: Optional[str] = None
    nationality: Optional[str] = None
    preferred_language: Optional[str] = None
    # Phone number changes require OTP; handled via /auth/send-otp + /auth/verify-otp
    traveler_profile: Optional[TravelerProfileInput] = None


# ---------------------------------------------------------------------------
# Account actions
# ---------------------------------------------------------------------------
class DeactivateAccountRequest(BaseModel):
    password: str = Field(min_length=1, max_length=72)
    reason: Optional[str] = None

    @field_validator("password")
    @classmethod
    def password_byte_length(cls, v: str) -> str:
        if len(v.encode("utf-8")) > 72:
            raise ValueError("Password cannot exceed 72 bytes (avoid special Unicode characters)")
        return v


class DeleteAccountRequest(BaseModel):
    password: str = Field(min_length=1, max_length=72)
    confirm_text: str = Field(description="Must be exactly 'DELETE MY ACCOUNT'")

    @field_validator("password")
    @classmethod
    def password_byte_length(cls, v: str) -> str:
        if len(v.encode("utf-8")) > 72:
            raise ValueError("Password cannot exceed 72 bytes (avoid special Unicode characters)")
        return v

    @field_validator("confirm_text")
    @classmethod
    def must_confirm(cls, v: str) -> str:
        if v != "DELETE MY ACCOUNT":
            raise ValueError("confirm_text must be exactly 'DELETE MY ACCOUNT'")
        return v
