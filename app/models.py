import enum
from datetime import date, datetime, time
from decimal import Decimal

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Date, DateTime, Enum, ForeignKey, ForeignKeyConstraint,
    Integer, Numeric, String, Time, Text, UniqueConstraint, Index, func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Role(str, enum.Enum):
    ADMIN = 'admin'
    MANAGER = 'manager'
    EMPLOYEE = 'employee'


def role_column():
    return Enum(Role, values_callable=lambda roles: [r.value for r in roles],
                native_enum=False, create_constraint=True, name='role')


class Employee(Base):
    __tablename__ = 'employees'
    __table_args__ = (
        Index('ix_employee_status_name', 'is_active', 'last_name', 'first_name', 'id'),
        CheckConstraint('birth_month BETWEEN 1 AND 12', name='birth_month_range'),
        CheckConstraint(
            'birth_day BETWEEN 1 AND CASE WHEN birth_month = 2 THEN 29 '
            'WHEN birth_month IN (4, 6, 9, 11) THEN 30 ELSE 31 END',
            name='birth_day_range',
        ),
        CheckConstraint('birth_year IS NULL OR birth_year BETWEEN 1 AND 9999',
                        name='birth_year_range'),
        CheckConstraint(
            'birth_year IS NULL OR birth_month != 2 OR birth_day != 29 OR '
            '(birth_year % 4 = 0 AND (birth_year % 100 != 0 OR birth_year % 400 = 0))',
            name='birth_leap_year',
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version: Mapped[int] = mapped_column(Integer, server_default='1')
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100))
    patronymic: Mapped[str | None] = mapped_column(String(100))
    birth_day: Mapped[int] = mapped_column(Integer)
    birth_month: Mapped[int] = mapped_column(Integer)
    birth_year: Mapped[int | None] = mapped_column(Integer)
    department: Mapped[str | None] = mapped_column(String(200))
    position: Mapped[str | None] = mapped_column(String(200))
    hired_on: Mapped[date | None] = mapped_column(Date)
    comment: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default='true')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class User(Base):
    __tablename__ = 'users'
    __table_args__ = (CheckConstraint('telegram_id > 0', name='positive_telegram_id'),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    employee_id: Mapped[int | None] = mapped_column(
        ForeignKey('employees.id', ondelete='RESTRICT'), unique=True,
    )
    role: Mapped[Role] = mapped_column(role_column())
    is_active: Mapped[bool] = mapped_column(Boolean, server_default='true')
    access_epoch: Mapped[int] = mapped_column(Integer, server_default='1')
    is_bootstrap: Mapped[bool] = mapped_column(Boolean, server_default='false')
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Invitation(Base):
    __tablename__ = 'invitations'
    __table_args__ = (
        CheckConstraint('expires_at > created_at', name='invitation_ttl'),
        CheckConstraint('(used_at IS NULL) = (used_by_id IS NULL)', name='invitation_usage'),
        CheckConstraint('NOT (used_at IS NOT NULL AND revoked_at IS NOT NULL)',
                        name='invitation_terminal_state'),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_digest: Mapped[str] = mapped_column(String(64), unique=True)
    role: Mapped[Role] = mapped_column(role_column())
    employee_id: Mapped[int | None] = mapped_column(ForeignKey('employees.id', ondelete='RESTRICT'))
    created_by_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    used_by_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'))


class EmployeeDeletion(Base):
    __tablename__ = 'employee_deletions'

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_digest: Mapped[str] = mapped_column(String(64), unique=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey('employees.id', ondelete='CASCADE'))
    actor_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'))
    employee_version: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ReminderSettings(Base):
    __tablename__ = 'reminder_settings'
    __table_args__ = (
        CheckConstraint('id = 1', name='single_reminder_settings'),
        CheckConstraint('send_hour BETWEEN 0 AND 23 AND send_minute BETWEEN 0 AND 59', name='reminder_time'),
        CheckConstraint("leap_policy IN ('feb28', 'mar1')", name='leap_policy'),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    timezone: Mapped[str] = mapped_column(String(100), server_default='Europe/Minsk')
    send_hour: Mapped[int] = mapped_column(Integer, server_default='9')
    send_minute: Mapped[int] = mapped_column(Integer, server_default='0')
    leap_policy: Mapped[str] = mapped_column(String(10), server_default='feb28')


class RecipientChat(Base):
    __tablename__ = 'recipient_chats'
    __table_args__ = (
        CheckConstraint("(kind = 'private' AND chat_id > 0 AND user_id IS NOT NULL) OR "
                        "(kind = 'group' AND chat_id < 0 AND user_id IS NULL)", name='recipient_kind'),
        CheckConstraint("jsonb_typeof(days) = 'array' AND days <@ '[0, 1, 3, 7]'::jsonb", name='recipient_days'),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chat_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    kind: Mapped[str] = mapped_column(String(10))
    user_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'), unique=True)
    authorized: Mapped[bool] = mapped_column(Boolean, server_default='false')
    approved_by_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default='true')
    days: Mapped[list[int]] = mapped_column(JSONB, server_default='[7, 3, 1, 0]')
    extra_workday: Mapped[bool] = mapped_column(Boolean, server_default='true')


class NonworkingDay(Base):
    __tablename__ = 'nonworking_days'
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    is_working: Mapped[bool] = mapped_column(Boolean)


class CorporateEvent(Base):
    __tablename__ = 'events'
    __table_args__ = (
        CheckConstraint('length(btrim(title)) > 0', name='event_title'),
        CheckConstraint("jsonb_typeof(days) = 'array' AND days <@ '[0, 1, 3, 7]'::jsonb", name='event_days'),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    version: Mapped[int] = mapped_column(Integer, server_default='1')
    title: Mapped[str] = mapped_column(String(160))
    starts_on: Mapped[date] = mapped_column(Date)
    starts_at: Mapped[time | None] = mapped_column(Time)
    location: Mapped[str | None] = mapped_column(String(160))
    annual: Mapped[bool] = mapped_column(Boolean, server_default='false')
    cancelled: Mapped[bool] = mapped_column(Boolean, server_default='false')
    responsible_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'))
    all_private: Mapped[bool] = mapped_column(Boolean, server_default='true')
    days: Mapped[list[int]] = mapped_column(JSONB, server_default='[7, 3, 1, 0]')


class EventRecipient(Base):
    __tablename__ = 'event_recipients'
    event_id: Mapped[int] = mapped_column(ForeignKey('events.id', ondelete='CASCADE'), primary_key=True)
    recipient_id: Mapped[int] = mapped_column(ForeignKey('recipient_chats.id', ondelete='RESTRICT'), primary_key=True)


class NotificationLog(Base):
    __tablename__ = 'notification_logs'
    __table_args__ = (
        UniqueConstraint('event_key', 'occurrence', 'recipient_id', 'scheduled_day', 'kind', name='notification_event_key'),
        CheckConstraint("status IN ('pending', 'sending', 'retry', 'sent', 'skipped', 'failed')", name='notification_status'),
        CheckConstraint('attempts >= 0', name='notification_attempts'),
        Index('ix_notification_ready', 'status', 'next_attempt_at'),
    )
    event_id: Mapped[int | None] = mapped_column(ForeignKey('events.id', ondelete='RESTRICT'))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_key: Mapped[str] = mapped_column(String(80))
    collection_id: Mapped[int | None] = mapped_column(ForeignKey('collections.id', ondelete='RESTRICT'))
    employee_id: Mapped[int | None] = mapped_column(ForeignKey('employees.id', ondelete='SET NULL'))
    occurrence: Mapped[date] = mapped_column(Date)
    recipient_id: Mapped[int] = mapped_column(ForeignKey('recipient_chats.id', ondelete='RESTRICT'))
    scheduled_day: Mapped[date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(20), server_default='birthday')
    reasons: Mapped[list[str]] = mapped_column(JSONB)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10), server_default='pending')
    attempts: Mapped[int] = mapped_column(Integer, server_default='0')
    claim_token: Mapped[str | None] = mapped_column(String(32))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    uncertain: Mapped[bool] = mapped_column(Boolean, server_default='false')
    last_error: Mapped[str | None] = mapped_column(String(40))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    telegram_message_id: Mapped[int | None] = mapped_column(BigInteger)


class Collection(Base):
    __tablename__ = 'collections'
    __table_args__ = (
        CheckConstraint("status IN ('open', 'closed', 'archived')", name='collection_status'),
        CheckConstraint("target IS NULL OR (target >= 0 AND target != 'NaN'::numeric)", name='collection_target'),
        CheckConstraint("fixed_amount IS NULL OR (fixed_amount > 0 AND fixed_amount != 'NaN'::numeric)", name='collection_fixed'),
        CheckConstraint("gift_cost >= 0 AND gift_cost != 'NaN'::numeric", name='collection_cost'),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name='collection_currency'),
    )
    event_id: Mapped[int | None] = mapped_column(ForeignKey('events.id', ondelete='RESTRICT'))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    beneficiary_id: Mapped[int | None] = mapped_column(ForeignKey('employees.id', ondelete='RESTRICT'))
    responsible_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'))
    created_by_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'))
    opened_on: Mapped[date] = mapped_column(Date)
    deadline: Mapped[date] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(3), server_default='BYN')
    target: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    fixed_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    gift_cost: Mapped[Decimal] = mapped_column(Numeric(14, 2), server_default='0')
    status: Mapped[str] = mapped_column(String(10), server_default='open')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CollectionParticipant(Base):
    __tablename__ = 'collection_participants'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    collection_id: Mapped[int] = mapped_column(ForeignKey('collections.id', ondelete='RESTRICT'))
    employee_id: Mapped[int] = mapped_column(ForeignKey('employees.id', ondelete='RESTRICT'))
    included: Mapped[bool] = mapped_column(Boolean, server_default='true')
    opted_out: Mapped[bool] = mapped_column(Boolean, server_default='false')
    __table_args__ = (UniqueConstraint('collection_id', 'employee_id', name='collection_member'),
                      UniqueConstraint('id', 'collection_id', name='participant_collection_key'))


class CollectionHiddenUser(Base):
    __tablename__ = 'collection_hidden_users'
    collection_id: Mapped[int] = mapped_column(ForeignKey('collections.id', ondelete='RESTRICT'), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'), primary_key=True)


class ContributionTransaction(Base):
    __tablename__ = 'contribution_transactions'
    __table_args__ = (
        UniqueConstraint('collection_id', 'operation_key', name='contribution_operation'),
        CheckConstraint("(kind = 'payment' AND amount > 0) OR (kind = 'refund' AND amount < 0)", name='contribution_sign'),
        CheckConstraint("amount != 'NaN'::numeric", name='contribution_finite'),
        ForeignKeyConstraint(['participant_id', 'collection_id'],
                             ['collection_participants.id', 'collection_participants.collection_id'],
                             name='contribution_member_collection', ondelete='RESTRICT'),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    collection_id: Mapped[int] = mapped_column(ForeignKey('collections.id', ondelete='RESTRICT'))
    participant_id: Mapped[int] = mapped_column(ForeignKey('collection_participants.id', ondelete='RESTRICT'))
    author_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'))
    kind: Mapped[str] = mapped_column(String(10))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    operation_key: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditLog(Base):
    __tablename__ = 'audit_logs'
    __table_args__ = (Index('ix_audit_actor_time','actor_id','created_at','id'),Index('ix_audit_entity_time','entity','created_at','id'),Index('ix_audit_time','created_at','id'),Index('ix_audit_object_id','entity','entity_id','id'))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'))
    collection_id: Mapped[int | None] = mapped_column(ForeignKey('collections.id', ondelete='RESTRICT'))
    entity: Mapped[str] = mapped_column(String(30))
    entity_id: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(40))
    actor_name: Mapped[str | None] = mapped_column(String(220))
    actor_role: Mapped[str | None] = mapped_column(String(20))
    object_name: Mapped[str | None] = mapped_column(String(220))
    source: Mapped[str] = mapped_column(String(20), server_default='unknown')
    correlation_id: Mapped[str | None] = mapped_column(String(36))
    result: Mapped[str] = mapped_column(String(20), server_default='success')
    details: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WishlistItem(Base):
    __tablename__ = 'wishlist_items'
    __table_args__ = (
        CheckConstraint('length(btrim(title)) > 0', name='wishlist_title'),
        CheckConstraint("estimated_cost IS NULL OR (estimated_cost >= 0 AND estimated_cost != 'NaN'::numeric)", name='wishlist_cost'),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name='wishlist_currency'),
        Index('ix_wishlist_employee', 'employee_id', 'id'),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_key: Mapped[str | None] = mapped_column(String(100), unique=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey('employees.id', ondelete='CASCADE'))
    title: Mapped[str] = mapped_column(String(200))
    url: Mapped[str | None] = mapped_column(String(2048))
    estimated_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(3), server_default='BYN')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EmployeeImport(Base):
    __tablename__ = 'employee_imports'
    id: Mapped[int] = mapped_column(primary_key=True)
    token_digest: Mapped[str] = mapped_column(String(64), unique=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'))
    payload: Mapped[list[dict]] = mapped_column(JSONB)
    mode: Mapped[str] = mapped_column(String(10), server_default='create')
    review: Mapped[list[dict]] = mapped_column(JSONB, server_default='[]')
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ApiSession(Base):
    __tablename__ = 'api_sessions'
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    access_epoch: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ApiRequest(Base):
    __tablename__ = 'api_requests'
    __table_args__ = (UniqueConstraint('actor_id', 'operation', 'key', name='api_request_key'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    operation: Mapped[str] = mapped_column(String(120))
    key: Mapped[str] = mapped_column(String(36))
    payload_digest: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict | None] = mapped_column(JSONB)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class ApiRateBucket(Base):
    __tablename__ = 'api_rate_buckets'
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, server_default='1')
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class ApiLaunch(Base):
    __tablename__ = 'api_launches'
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, server_default='1')
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class FileDelivery(Base):
    __tablename__ = 'file_deliveries'
    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'))
    session_digest: Mapped[str] = mapped_column(ForeignKey('api_sessions.digest', ondelete='CASCADE'))
    parameters: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(20), server_default='pending')
    reason: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ManualBroadcast(Base):
    """Manually confirmed, short-lived delivery intent. Body is cleared when terminal."""
    __tablename__ = 'manual_broadcasts'
    __table_args__ = (
        CheckConstraint("status IN ('draft','queued','finished','cancelled','expired')", name='manual_broadcast_status'),
        CheckConstraint("body IS NULL OR length(body) BETWEEN 1 AND 1000", name='manual_broadcast_body'),
        Index('ix_manual_broadcast_status', 'status', 'id'),
        Index('ix_manual_broadcast_confirmed', 'confirmed_at'),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'))
    actor_epoch: Mapped[int] = mapped_column(Integer)
    body: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), server_default='draft')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ManualBroadcastRecipient(Base):
    __tablename__ = 'manual_broadcast_recipients'
    __table_args__ = (
        CheckConstraint("status IN ('pending','attempting','sent','error','uncertain','skipped')", name='manual_broadcast_recipient_status'),
        Index('ix_manual_broadcast_recipient_state', 'broadcast_id', 'status', 'user_id'),
    )
    broadcast_id: Mapped[int] = mapped_column(ForeignKey('manual_broadcasts.id', ondelete='CASCADE'), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'), primary_key=True)
    access_epoch: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), server_default='pending')
    attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
