from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel, ConfigDict, JsonValue as JSONValue, field_validator


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=False)


class TimeStampedContract(ContractModel):
    timestamp: datetime

    @field_validator("timestamp")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timestamp must include a timezone")
        return value
