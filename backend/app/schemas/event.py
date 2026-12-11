from datetime import datetime

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.event import Event


def _validate_non_blank_text(value: str, *, field_label: str, max_length: int) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError(f"{field_label} must not be empty or whitespace-only")
    if len(stripped) > max_length:
        raise ValueError(f"{field_label} must be at most {max_length} characters")
    return stripped


def validate_strict_int(value: object, *, field_label: str, min_value: int = 0) -> int:
    """Validate that value is a strict integer (not bool or float) >= min_value."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_label} must be a whole integer")
    if value < min_value:
        if min_value == 0:
            raise ValueError(f"{field_label} must be non-negative")
        raise ValueError(f"{field_label} must be at least {min_value}")
    return value


def _validate_strict_non_negative_int(value: object, *, field_label: str) -> int:
    return validate_strict_int(value, field_label=field_label, min_value=0)


class EventCreateRequest(BaseModel):
    """Payload for creating a new event."""

    event_code: str = Field(..., min_length=1, max_length=50)
    name: str = Field(..., min_length=1, max_length=200)
    venue: str = Field(..., min_length=1, max_length=200)
    category: str = Field(..., min_length=1, max_length=100)
    event_datetime: datetime
    ticket_price_paise: int = Field(..., ge=0)
    available_seats: int = Field(..., ge=0)

    @field_validator("event_code")
    @classmethod
    def validate_event_code(cls, value: str) -> str:
        return _validate_non_blank_text(value, field_label="event_code", max_length=50)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _validate_non_blank_text(value, field_label="name", max_length=200)

    @field_validator("venue")
    @classmethod
    def validate_venue(cls, value: str) -> str:
        return _validate_non_blank_text(value, field_label="venue", max_length=200)

    @field_validator("category")
    @classmethod
    def validate_category(cls, value: str) -> str:
        return _validate_non_blank_text(value, field_label="category", max_length=100)

    @field_validator("ticket_price_paise", mode="before")
    @classmethod
    def validate_ticket_price_paise(cls, value: object) -> int:
        return _validate_strict_non_negative_int(value, field_label="ticket_price_paise")

    @field_validator("available_seats", mode="before")
    @classmethod
    def validate_available_seats(cls, value: object) -> int:
        return _validate_strict_non_negative_int(value, field_label="available_seats")


class EventUpdateRequest(BaseModel):
    """Payload for updating supported event fields without overwriting omitted fields."""

    event_code: str | None = Field(default=None, min_length=1, max_length=50)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    venue: str | None = Field(default=None, min_length=1, max_length=200)
    category: str | None = Field(default=None, min_length=1, max_length=100)
    event_datetime: datetime | None = None
    ticket_price_paise: int | None = Field(default=None, ge=0)
    available_seats: int | None = Field(default=None, ge=0)

    @field_validator("event_code")
    @classmethod
    def validate_event_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_non_blank_text(value, field_label="event_code", max_length=50)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_non_blank_text(value, field_label="name", max_length=200)

    @field_validator("venue")
    @classmethod
    def validate_venue(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_non_blank_text(value, field_label="venue", max_length=200)

    @field_validator("category")
    @classmethod
    def validate_category(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_non_blank_text(value, field_label="category", max_length=100)

    @field_validator("ticket_price_paise", mode="before")
    @classmethod
    def validate_ticket_price_paise(cls, value: object) -> int | None:
        if value is None:
            return None
        return _validate_strict_non_negative_int(value, field_label="ticket_price_paise")

    @field_validator("available_seats", mode="before")
    @classmethod
    def validate_available_seats(cls, value: object) -> int | None:
        if value is None:
            return None
        return _validate_strict_non_negative_int(value, field_label="available_seats")

    @model_validator(mode="after")
    def validate_update_fields(self) -> "EventUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided for update")
        for field_name in self.model_fields_set:
            if getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null")
        return self


class EventResponse(BaseModel):
    """Public event representation returned by event APIs."""

    id: int
    event_code: str
    name: str
    venue: str
    category: str
    event_datetime: str
    ticket_price_paise: int
    available_seats: int
    created_at: str

    @classmethod
    def from_event(cls, event: Event) -> "EventResponse":
        return cls(
            id=event.id,
            event_code=event.event_code,
            name=event.name,
            venue=event.venue,
            category=event.category,
            event_datetime=event.event_datetime,
            ticket_price_paise=event.ticket_price_paise,
            available_seats=event.available_seats,
            created_at=event.created_at,
        )


class DeleteEventResponse(BaseModel):
    """Confirmation payload returned when an event is deleted."""

    message: str
    id: int


class AddSeatsRequest(BaseModel):
    """Payload for adding seats to an existing event."""

    seats: int = Field(..., ge=1)

    @field_validator("seats", mode="before")
    @classmethod
    def validate_seats(cls, value: object) -> int:
        return validate_strict_int(value, field_label="seats", min_value=1)
