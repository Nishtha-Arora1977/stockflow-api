from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Register(StrictInput):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.lower()


class StaffCreate(Register):
    role: Literal["staff", "customer"] = "staff"


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    email: str
    role: str
    is_active: bool


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ProductCreate(StrictInput):
    sku: str = Field(min_length=2, max_length=64, pattern=r"^[A-Z0-9][A-Z0-9_-]+$")
    name: str = Field(min_length=2, max_length=120)
    price_paise: int = Field(gt=0, le=100_000_000, strict=True)
    initial_stock: int = Field(default=0, ge=0, le=1_000_000, strict=True)


class ProductUpdate(StrictInput):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    price_paise: int | None = Field(default=None, gt=0, le=100_000_000, strict=True)
    is_active: bool | None = None

    @model_validator(mode="after")
    def nonempty(self):
        values = self.model_dump(exclude_unset=True)
        if not values or any(value is None for value in values.values()):
            raise ValueError("Provide at least one non-null field")
        return self


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    sku: str
    name: str
    price_paise: int
    stock: int
    is_active: bool


class StockAdjust(StrictInput):
    delta: int = Field(ge=-1_000_000, le=1_000_000, strict=True)
    reason: str = Field(min_length=3, max_length=200)

    @field_validator("delta")
    @classmethod
    def nonzero(cls, value: int) -> int:
        if value == 0:
            raise ValueError("Stock adjustment cannot be zero")
        return value


class MovementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    product_id: str
    actor_id: str
    order_id: str | None
    delta: int
    balance_after: int
    reason: str
    created_at: datetime


class OrderLine(StrictInput):
    product_id: UUID
    quantity: int = Field(gt=0, le=10_000, strict=True)


class OrderCreate(StrictInput):
    items: list[OrderLine] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def unique_products(self):
        ids = [item.product_id for item in self.items]
        if len(set(ids)) != len(ids):
            raise ValueError("List each product once; use quantity for multiple units")
        return self


class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    product_id: str
    quantity: int
    unit_price_paise: int


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    customer_id: str
    status: str
    total_paise: int
    created_at: datetime
    items: list[OrderItemOut]
