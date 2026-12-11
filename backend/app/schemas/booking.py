from pydantic import BaseModel, Field, field_validator

from app.models.booking import Booking
from app.schemas.event import validate_strict_int


class BookingCreateRequest(BaseModel):
    """Payload for booking tickets for an event."""

    tickets: int = Field(..., ge=1)

    @field_validator("tickets", mode="before")
    @classmethod
    def validate_tickets(cls, value: object) -> int:
        return validate_strict_int(value, field_label="tickets", min_value=1)


class BookingResponse(BaseModel):
    """Public booking representation returned after ticket booking."""

    id: int
    user_id: int
    event_id: int
    tickets: int
    total_price_paise: int
    booked_at: str
    status: str

    @classmethod
    def from_booking(cls, booking: Booking) -> "BookingResponse":
        return cls(
            id=booking.id,
            user_id=booking.user_id,
            event_id=booking.event_id,
            tickets=booking.tickets,
            total_price_paise=booking.total_price_paise,
            booked_at=booking.booked_at,
            status=booking.status,
        )
