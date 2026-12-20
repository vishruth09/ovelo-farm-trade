from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

# Decimals are serialized as strings to avoid float rounding in money/quantity values
Dec = Annotated[Decimal, PlainSerializer(lambda v: str(v), return_type=str, when_used="json")]
OptDec = Annotated[Decimal | None, PlainSerializer(lambda v: None if v is None else str(v), return_type=str | None,
                                                    when_used="json")]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Message(BaseModel):
    detail: str


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


ClientRef = Annotated[str | None, Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_\-:.]+$")]

__all__ = ["ORM", "Message", "Page", "Dec", "OptDec", "ClientRef", "date", "datetime", "Decimal"]
