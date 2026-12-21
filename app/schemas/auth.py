from pydantic import EmailStr, Field, field_validator

from app.schemas.base import Name, StrictModel, validate_password_strength


class RegisterSchema(StrictModel):
    company_name: str = Field(min_length=2, max_length=150)
    tax_id: str | None = Field(default=None, max_length=50)
    first_name: Name
    last_name: Name
    email: EmailStr
    password: str

    @field_validator("email")
    @classmethod
    def lower_email(cls, v):
        return v.lower()

    @field_validator("password")
    @classmethod
    def check_password(cls, v):
        return validate_password_strength(v)

    @field_validator("company_name", "tax_id")
    @classmethod
    def strip_text(cls, v):
        return v.strip() or None if isinstance(v, str) else v


class LoginSchema(StrictModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def lower_email(cls, v):
        return v.lower()


class ChangePasswordSchema(StrictModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str

    @field_validator("new_password")
    @classmethod
    def check_password(cls, v):
        return validate_password_strength(v)