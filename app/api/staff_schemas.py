from pydantic import BaseModel
from app.api.schemas import DateOutput, EmployeeOutput, Page


class BirthdayOutput(DateOutput):
    id: int
    first_name: str
    last_name: str
    department: str | None = None
    position: str | None = None


class EmployeeDetail(EmployeeOutput):
    can_archive: bool
    can_delete: bool
    can_link: bool
    linked_account: str | None = None


class OverviewOutput(BaseModel):
    items: list[BirthdayOutput]
    local_date: str
    display_date: str


class EmployeeList(Page[BirthdayOutput]):
    total: int


class DashboardOutput(BaseModel):
    active: int
    archived: int
    empty_wishes: int
    birthdays_7: int
    birthdays_30: int
    unconnected: int | None = None
    notification_errors: int | None = None
    local_date: str
    display_date: str


class UserOutput(BaseModel):
    id: str
    name: str
    role: str
    active: bool
    employee_id: int | None
    started: bool
    assigned: bool
    revision: str


class InvitationOutput(BaseModel):
    id: int
    role: str
    employee_id: int | None
    status: str
    expires_at: str
    display_expiry: str


class InvitationCreated(BaseModel):
    id: int
    url: str
    display_expiry: str


class TokenOutput(BaseModel):
    token: str


class OkOutput(BaseModel):
    ok: bool
