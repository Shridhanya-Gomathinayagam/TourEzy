from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session
from ..core.database import get_db
from ..schemas.user import (
    UserCreate,
    UserLogin,
    GoogleLoginRequest,
    ForgotPasswordRequest,
    ResetPasswordRequest,
    ChangePasswordRequest,
    RefreshTokenRequest,
    LogoutRequest,
    Token,
    User,
    UserProfileResponse,
    UserProfileUpdate,
    SendOTPRequest,
    VerifyOTPRequest,
    EmergencyContactCreate,
    EmergencyContactUpdate,
    EmergencyContactRead,
    SessionRead,
    DeactivateAccountRequest,
    DeleteAccountRequest,
)
from ..services.auth_service import AuthService
from ..api.deps import get_current_active_user, get_current_token_payload
from typing import List

router = APIRouter(prefix="/auth", tags=["authentication"])


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


# ---------------------------------------------------------------------------
# Signup & Login
# ---------------------------------------------------------------------------

@router.post("/signup", response_model=Token, summary="Register a new traveler")
def signup(user_data: UserCreate, request: Request, db: Session = Depends(get_db)):
    """
    Create a new traveler account.
    - Returns auth tokens immediately (no second /login needed).
    - Automatically sends a phone OTP — call /auth/verify-otp to unlock SOS features.
    """
    return AuthService(db).create_user(user_data, ip_address=_ip(request))


@router.post("/login", response_model=Token, summary="Email/password login")
def login(login_data: UserLogin, request: Request, db: Session = Depends(get_db)):
    return AuthService(db).authenticate_user(login_data, _ip(request))


@router.post("/google-login", response_model=Token, summary="Google OAuth login")
def google_login(login_data: GoogleLoginRequest, request: Request, db: Session = Depends(get_db)):
    return AuthService(db).authenticate_google_user(login_data, _ip(request))


@router.post("/refresh", response_model=Token, summary="Refresh access token")
def refresh_tokens(refresh_data: RefreshTokenRequest, db: Session = Depends(get_db)):
    return AuthService(db).refresh_access_token(refresh_data)


# ---------------------------------------------------------------------------
# OTP
# ---------------------------------------------------------------------------

@router.post("/send-otp", summary="Send OTP to phone or email")
def send_otp(
    request_data: SendOTPRequest,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """
    Supported otp_type values:
    - **phone_verification** — verify the user's own phone number
    - **email_verification** — verify the user's email address
    - **phone_change** — send OTP to a *new* phone before changing (requires `new_phone`)
    """
    return AuthService(db).send_otp(current_user, request_data)


@router.post("/verify-otp", summary="Verify an OTP code")
def verify_otp(
    request_data: VerifyOTPRequest,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """
    Verify OTP for phone_verification, email_verification, or phone_change.
    On success the relevant `is_phone_verified` / `is_email_verified` flag is set to true.
    """
    return AuthService(db).verify_otp(current_user, request_data, ip_address=_ip(request))


# ---------------------------------------------------------------------------
# Password management
# ---------------------------------------------------------------------------

@router.post("/forgot-password", summary="Request a password reset link")
def forgot_password(request_data: ForgotPasswordRequest, db: Session = Depends(get_db)):
    return AuthService(db).request_password_reset(request_data)


@router.post("/reset-password", summary="Reset password using the reset token")
def reset_password(request_data: ResetPasswordRequest, db: Session = Depends(get_db)):
    return AuthService(db).reset_password(request_data)


@router.post("/change-password", summary="Change password for the logged-in user")
def change_password(
    request_data: ChangePasswordRequest,
    current_user: User = Depends(get_current_active_user),
    token_payload: dict = Depends(get_current_token_payload),
    db: Session = Depends(get_db),
):
    """Changes password and invalidates all other active sessions (current session stays alive)."""
    current_session_id = token_payload.get("sid")
    return AuthService(db).change_password(current_user.id, request_data, current_session_id)


# ---------------------------------------------------------------------------
# Logout
# ---------------------------------------------------------------------------

@router.post("/logout", summary="Logout current or all sessions")
def logout(
    logout_data: LogoutRequest,
    current_user: User = Depends(get_current_active_user),
    token_payload: dict = Depends(get_current_token_payload),
    db: Session = Depends(get_db),
):
    return AuthService(db).logout(current_user.id, token_payload, logout_data.logout_all_devices)


# ---------------------------------------------------------------------------
# Current user info
# ---------------------------------------------------------------------------

@router.get("/me", response_model=User, summary="Get current user (lightweight)")
def get_current_user_info(current_user: User = Depends(get_current_active_user)):
    return current_user


@router.get("/profile", response_model=UserProfileResponse, summary="Get full profile with contacts & preferences")
def get_user_profile(
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    return AuthService(db).get_user_profile(current_user.id)


@router.put("/profile", response_model=UserProfileResponse, summary="Update profile & traveler preferences")
def update_user_profile(
    update_data: UserProfileUpdate,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """
    Phone number changes are handled separately via /auth/send-otp (phone_change) +
    /auth/verify-otp to ensure ownership is verified.
    """
    return AuthService(db).update_user_profile(current_user.id, update_data)


# ---------------------------------------------------------------------------
# Session management
# ---------------------------------------------------------------------------

@router.get("/sessions", response_model=List[SessionRead], summary="List all active sessions")
def list_sessions(
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    return AuthService(db).get_active_sessions(current_user.id)


@router.delete("/sessions/{session_id}", summary="Revoke a specific session (remote sign-out)")
def revoke_session(
    session_id: str,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    token_payload: dict = Depends(get_current_token_payload),
    db: Session = Depends(get_db),
):
    current_session_id = token_payload.get("sid")
    return AuthService(db).revoke_session(current_user.id, session_id, current_session_id, _ip(request))


# ---------------------------------------------------------------------------
# Emergency contacts
# ---------------------------------------------------------------------------

@router.get("/emergency-contacts", response_model=List[EmergencyContactRead], summary="List emergency contacts")
def list_emergency_contacts(
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    return AuthService(db).get_emergency_contacts(current_user.id)


@router.post("/emergency-contacts", response_model=EmergencyContactRead, summary="Add an emergency contact")
def add_emergency_contact(
    contact_data: EmergencyContactCreate,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    return AuthService(db).add_emergency_contact(current_user.id, contact_data)


@router.put("/emergency-contacts/{contact_id}", response_model=EmergencyContactRead, summary="Update an emergency contact")
def update_emergency_contact(
    contact_id: int,
    contact_data: EmergencyContactUpdate,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    return AuthService(db).update_emergency_contact(current_user.id, contact_id, contact_data)


@router.delete("/emergency-contacts/{contact_id}", summary="Remove an emergency contact")
def delete_emergency_contact(
    contact_id: int,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    return AuthService(db).delete_emergency_contact(current_user.id, contact_id)


# ---------------------------------------------------------------------------
# Account lifecycle
# ---------------------------------------------------------------------------

@router.post("/deactivate", summary="Temporarily deactivate account")
def deactivate_account(
    request_data: DeactivateAccountRequest,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """Soft-deactivates the account. Contact support to reactivate."""
    return AuthService(db).deactivate_account(current_user, request_data, _ip(request))


@router.delete("/account", summary="Permanently delete account (irreversible)")
def delete_account(
    request_data: DeleteAccountRequest,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """
    Permanently deletes the account and all associated data.
    Requires typing 'DELETE MY ACCOUNT' in confirm_text.
    """
    return AuthService(db).delete_account(current_user, request_data, _ip(request))
