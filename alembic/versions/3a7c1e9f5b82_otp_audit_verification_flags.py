"""otp audit and verification flags

Revision ID: 3a7c1e9f5b82
Revises: 8f1d9f2f4e3a
Create Date: 2026-05-04 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

revision = "3a7c1e9f5b82"
down_revision = "8f1d9f2f4e3a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # --- users: phone & email verification flags ---
    op.add_column("users", sa.Column("is_phone_verified", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("users", sa.Column("is_email_verified", sa.Boolean(), nullable=False, server_default=sa.text("false")))

    # --- otp_records ---
    op.create_table(
        "otp_records",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("identifier", sa.String(), nullable=False),
        sa.Column("otp_type", sa.String(), nullable=False),
        sa.Column("otp_hash", sa.String(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.create_index("ix_otp_records_identifier", "otp_records", ["identifier"], unique=False)
    op.create_index("ix_otp_records_otp_type", "otp_records", ["otp_type"], unique=False)

    # --- auth_audit_logs ---
    op.create_table(
        "auth_audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("ip_address", sa.String(), nullable=True),
        sa.Column("device_id", sa.String(), nullable=True),
        sa.Column("extra", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.create_index("ix_auth_audit_logs_user_id", "auth_audit_logs", ["user_id"], unique=False)
    op.create_index("ix_auth_audit_logs_event_type", "auth_audit_logs", ["event_type"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_auth_audit_logs_event_type", table_name="auth_audit_logs")
    op.drop_index("ix_auth_audit_logs_user_id", table_name="auth_audit_logs")
    op.drop_table("auth_audit_logs")

    op.drop_index("ix_otp_records_otp_type", table_name="otp_records")
    op.drop_index("ix_otp_records_identifier", table_name="otp_records")
    op.drop_index("ix_otp_records_id", table_name="otp_records")

    op.drop_column("users", "is_email_verified")
    op.drop_column("users", "is_phone_verified")
