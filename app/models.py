import enum
from datetime import date, datetime

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Date, DateTime, Enum, ForeignKey,
    Integer, String, Text, func,
)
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
