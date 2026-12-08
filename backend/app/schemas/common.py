"""Common Pydantic schemas for shared patterns."""

from datetime import datetime

from pydantic import BaseModel, field_serializer


def serialize_utc(v: datetime | None) -> str | None:
    """Ensure naive datetimes from SQLite are serialized with Z suffix (UTC)."""
    if v is None:
        return None
    if v.tzinfo is None:
        return v.isoformat() + "Z"
    return v.isoformat()


class TimestampMixin(BaseModel):
    """Mixin providing datetime serialization for created_at and completed_at."""

    @field_serializer("created_at", check_fields=False)
    @classmethod
    def serialize_created_at(cls, v: datetime | None) -> str | None:
        return serialize_utc(v)

    @field_serializer("completed_at", check_fields=False)
    @classmethod
    def serialize_completed_at(cls, v: datetime | None) -> str | None:
        return serialize_utc(v)

    @field_serializer("started_at", check_fields=False)
    @classmethod
    def serialize_started_at(cls, v: datetime | None) -> str | None:
        return serialize_utc(v)


class PaginatedParams(BaseModel):
    skip: int = 0
    limit: int = 50


class ErrorResponse(BaseModel):
    detail: str


class MessageResponse(BaseModel):
    message: str


class DeleteResponse(BaseModel):
    message: str
    deleted_id: int
