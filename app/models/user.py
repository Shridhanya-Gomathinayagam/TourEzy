from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey, Text, Float, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from geoalchemy2 import Geometry
from ..core.database import Base

class User(Base):
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    name = Column(String, nullable=False)
    hashed_password = Column(String, nullable=True)
    auth_provider = Column(String, nullable=False, default="local")
    google_sub = Column(String, unique=True, index=True, nullable=True)
    phone_number = Column(String, unique=True, index=True, nullable=False)
    age = Column(Integer, nullable=False)
    country = Column(String, nullable=False)
    gender = Column(String, nullable=True)
    nationality = Column(String, nullable=True)
    preferred_language = Column(String, nullable=True)
    role = Column(String, nullable=False, default="traveler")
    is_active = Column(Boolean, default=True)
    is_phone_verified = Column(Boolean, nullable=False, default=False)
    is_email_verified = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    emergency_contacts = relationship("UserEmergencyContact", back_populates="user", cascade="all, delete-orphan")
    traveler_profile = relationship("TravelerProfile", back_populates="user", uselist=False, cascade="all, delete-orphan")
    auth_sessions = relationship("AuthSession", back_populates="user", cascade="all, delete-orphan")

class Tourist(Base):
    __tablename__ = "tourists"
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True)
    digital_id = Column(String, unique=True, index=True)
    kyc_status = Column(String, default="pending")  # pending, verified, rejected
    aadhaar_number = Column(String)
    passport_number = Column(String)
    phone_number = Column(String)
    safety_score = Column(Float, default=8.0)
    current_location = Column(Geometry('POINT'))
    blockchain_hash = Column(String)  # Reference to blockchain record
    
    # Relationships
    user = relationship("User", backref="tourist_profile")
    trips = relationship("Trip", back_populates="tourist")
    alerts = relationship("Alert", back_populates="tourist")
    locations = relationship("Location", back_populates="tourist")

class Police(Base):
    __tablename__ = "police"
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True)
    police_id = Column(String, unique=True, index=True)
    station = Column(String)
    jurisdiction = Column(String)
    rank = Column(String)
    
    # Relationships
    user = relationship("User", backref="police_profile")

class TourismDept(Base):
    __tablename__ = "tourism_dept"
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True)
    employee_id = Column(String, unique=True, index=True)
    department = Column(String)
    region = Column(String)
    designation = Column(String)
    
    # Relationships
    user = relationship("User", backref="tourism_profile")


class UserEmergencyContact(Base):
    __tablename__ = "user_emergency_contacts"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    relation = Column(String, nullable=False)
    phone = Column(String, nullable=False)
    email = Column(String, nullable=True)
    priority = Column(Integer, nullable=False, default=1)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User", back_populates="emergency_contacts")


class TravelerProfile(Base):
    __tablename__ = "traveler_profiles"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False, index=True)
    traveler_type = Column(String, nullable=True)  # solo, group, family, couple
    travel_style = Column(String, nullable=True)  # budget, mid-range, luxury
    travel_frequency = Column(String, nullable=True)  # rarely, occasionally, frequently
    preferred_trip_duration = Column(String, nullable=True)
    trip_planning_style = Column(String, nullable=True)  # planned, spontaneous
    interests = Column(Text, nullable=True)  # CSV tags
    preferred_climate = Column(String, nullable=True)
    place_preference = Column(String, nullable=True)  # crowded, peaceful
    transport_preference = Column(String, nullable=True)
    has_driving_license = Column(Boolean, nullable=True)
    medical_info = Column(Text, nullable=True)
    biggest_concern = Column(String, nullable=True)
    live_location_sharing = Column(Boolean, nullable=False, default=True)
    sos_alerts_enabled = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    user = relationship("User", back_populates="traveler_profile")


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    session_id = Column(String, unique=True, index=True, nullable=False)
    device_id = Column(String, index=True, nullable=True)
    device_name = Column(String, nullable=True)
    device_platform = Column(String, nullable=True)
    app_version = Column(String, nullable=True)
    refresh_token_hash = Column(String, nullable=False)
    refresh_expires_at = Column(DateTime(timezone=True), nullable=False)
    last_used_at = Column(DateTime(timezone=True), server_default=func.now())
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User", back_populates="auth_sessions")


class LoginAttempt(Base):
    __tablename__ = "login_attempts"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    email = Column(String, nullable=False, index=True)
    ip_address = Column(String, nullable=True)
    device_id = Column(String, nullable=True)
    success = Column(Boolean, nullable=False, default=False)
    reason = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    token_hash = Column(String, unique=True, index=True, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class TokenBlocklist(Base):
    __tablename__ = "token_blocklist"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    jti = Column(String, unique=True, index=True, nullable=False)
    token_type = Column(String, nullable=False)
    revoked_at = Column(DateTime(timezone=True), server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=False)


class OTPRecord(Base):
    __tablename__ = "otp_records"

    id = Column(Integer, primary_key=True, index=True)
    # The phone number or email the OTP was sent to
    identifier = Column(String, nullable=False, index=True)
    # phone_verification | email_verification | phone_change | emergency_contact_verify
    otp_type = Column(String, nullable=False, index=True)
    otp_hash = Column(String, nullable=False)
    attempts = Column(Integer, nullable=False, default=0)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    verified_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class AuthAuditLog(Base):
    __tablename__ = "auth_audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    # login | logout | password_changed | phone_changed | phone_verified | email_verified
    # session_revoked | account_deactivated | account_deleted | emergency_contact_added
    event_type = Column(String, nullable=False, index=True)
    ip_address = Column(String, nullable=True)
    device_id = Column(String, nullable=True)
    extra = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())