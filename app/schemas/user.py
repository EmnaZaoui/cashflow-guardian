from pydantic import EmailStr, field_validator

from app.models.user import Role
from app.schemas.base import Name, PartialUpdateModel, StrictModel, validate_password_strength


class UserCreateSchema(StrictModel):
    email: EmailStr
    first_name: Name
    last_name: Name
    role: Role
    password: str

    @field_validator("email")
    @classmethod
    def lower_email(cls, v):
        return v.lower()

    @field_validator("password")
    @classmethod
    def check_password(cls, v):
        return validate_password_strength(v)


class UserUpdateSchema(PartialUpdateModel):
    NON_NULLABLE = ("first_name", "last_name", "role", "is_active")

    first_name: Name | None = None
    last_name: Name | None = None
    role: Role | None = None
    is_active: bool | None = None