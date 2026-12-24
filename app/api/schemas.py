from datetime import date, time
from typing import Generic, TypeVar
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Launch(Input):
    init_data: str = Field(max_length=8192, min_length=1, repr=False)


class SessionOutput(BaseModel):
    access_token: str
    expires_at: str
    token_type: str


class DateOutput(BaseModel):
    next_birthday: str
    display_date: str
    weekday_ru: str
    days_until: int


class OwnProfile(DateOutput):
    id: int
    version: int
    first_name: str
    last_name: str
    birth_day: int
    birth_month: int
    birth_year: int | None


class EmployeeOutput(OwnProfile):
    patronymic: str | None
    department: str | None
    position: str | None
    hired_on: str | None
    comment: str | None
    is_active: bool
    hired_display: str | None = None


class ProfileWrite(Input):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    birth_day: StrictInt = Field(ge=1, le=31)
    birth_month: StrictInt = Field(ge=1, le=12)
    birth_year: StrictInt | None = Field(default=None, ge=1, le=9999)
    version: StrictInt | None = Field(default=None, ge=1)


class EmployeeWrite(ProfileWrite):
    patronymic: str | None = Field(default=None, max_length=100)
    department: str | None = Field(default=None, max_length=200)
    position: str | None = Field(default=None, max_length=200)
    hired_on: date | None = None
    comment: str | None = Field(default=None, max_length=1000)


class WishWrite(Input):
    title: str = Field(min_length=1, max_length=200)
    url: str | None = Field(default=None, max_length=2048)
    estimated_cost: str | None = Field(default=None, max_length=20)
    currency: str = Field(default='BYN', pattern='^[A-Z]{3}$')
    revision: str | None = None


class WishOutput(BaseModel):
    id: int
    employee_id: int
    title: str
    url: str | None
    estimated_cost: str | None
    currency: str
    revision: str


class DirectoryBirthday(BaseModel):
    first_name: str
    last_name: str
    birth_day: int
    birth_month: int


class MeOutput(BaseModel):
    role: str
    employee_id: int | None
    capabilities: list[str]
    local_date: str
    display_date: str
    display_name: str
    bot_username: str


T = TypeVar('T')
class Page(BaseModel, Generic[T]):
    items: list[T]
    page: int
    has_more: bool


class InvitationWrite(Input):
    role: str = Field(pattern='^(employee|manager|admin)$')
    hours: StrictInt = Field(default=24, ge=1, le=168)
    employee_id: StrictInt | None = Field(default=None, ge=1, lt=2**31)


class AccessWrite(Input):
    role: str | None = Field(default=None, pattern='^(employee|manager|admin)$')
    active: StrictBool | None = None
    revision: str


class LinkWrite(Input):
    telegram_id: str | None = Field(default=None, pattern='^[0-9]{1,19}$')
    version: StrictInt = Field(ge=1)


class Confirmation(Input):
    token: str = Field(min_length=24, max_length=24, repr=False)


class VersionInput(Input):
    version: StrictInt = Field(ge=1)


class NotificationWrite(Input):
    enabled: StrictBool
    days: list[StrictInt]
    extra: StrictBool = True


class SettingsWrite(Input):
    timezone: str = Field(max_length=100)
    hour: StrictInt = Field(ge=0, le=23)
    minute: StrictInt = Field(ge=0, le=59)
    policy: str = Field(pattern='^(feb28|mar1)$')
    revision: str


class WorkdayWrite(Input):
    day: date
    working: StrictBool | None


class AssignWrite(Input):
    enabled: StrictBool


class EventWrite(Input):
    title: str = Field(min_length=1, max_length=160)
    starts_on: date
    starts_at: time | None = None
    location: str | None = Field(default=None, max_length=160)
    annual: StrictBool = False
    responsible: str | None = Field(default=None, pattern='^[0-9]{1,19}$')
    recipients: list[StrictInt] | None = None
    days: list[StrictInt] = Field(default_factory=lambda: [7, 3, 1, 0])
    version: StrictInt | None = Field(default=None, ge=1)


class ProfilePatch(Input):
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    birth_day: StrictInt | None = Field(default=None, ge=1, le=31)
    birth_month: StrictInt | None = Field(default=None, ge=1, le=12)
    birth_year: StrictInt | None = Field(default=None, ge=1, le=9999)
    version: StrictInt = Field(ge=1)


class EmployeePatch(ProfilePatch):
    patronymic: str | None = Field(default=None, max_length=100)
    department: str | None = Field(default=None, max_length=200)
    position: str | None = Field(default=None, max_length=200)
    hired_on: date | None = None
    comment: str | None = Field(default=None, max_length=1000)


class WishPatch(Input):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    url: str | None = Field(default=None, max_length=2048)
    estimated_cost: str | None = Field(default=None, max_length=20)
    currency: str | None = Field(default=None, pattern='^[A-Z]{3}$')
    revision: str


class ErrorOutput(BaseModel):
    code: str
    message: str
    field_errors: dict[str, str]
