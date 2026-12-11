import sqlite3

from fastapi import APIRouter, Depends, HTTPException, status

from app.dependencies.auth import get_current_user
from app.dependencies.db import get_db
from app.models.user import User
from app.schemas.booking import BookingCreateRequest, BookingResponse
from app.services import booking_service
from app.services.booking_service import (
    BookingEventNotFoundError,
    EventAlreadyStartedError,
    InsufficientSeatsError,
)

router = APIRouter(prefix="/api/events", tags=["Bookings"])


@router.post(
    "/{event_id}/book",
    response_model=BookingResponse,
    status_code=status.HTTP_201_CREATED,
)
def book_event_tickets(
    event_id: int,
    payload: BookingCreateRequest,
    current_user: User = Depends(get_current_user),
    connection: sqlite3.Connection = Depends(get_db),
) -> BookingResponse:
    """Book tickets for an upcoming event as the authenticated user."""
    try:
        booking = booking_service.book_tickets(
            connection,
            event_id=event_id,
            user_id=current_user.id,
            tickets=payload.tickets,
        )
    except BookingEventNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except (EventAlreadyStartedError, InsufficientSeatsError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    return BookingResponse.from_booking(booking)
