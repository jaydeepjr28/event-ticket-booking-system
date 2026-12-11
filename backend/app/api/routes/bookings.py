import sqlite3

from fastapi import APIRouter, Depends, HTTPException, status

from app.dependencies.auth import get_current_user
from app.dependencies.db import get_db
from app.models.user import User
from app.schemas.booking import (
    BookingCreateRequest,
    BookingHistoryItemResponse,
    BookingResponse,
)
from app.services import booking_service
from app.services.booking_service import (
    BookingAlreadyCancelledError,
    BookingEventNotFoundError,
    BookingNotFoundError,
    BookingOwnershipError,
    EventAlreadyStartedError,
    InsufficientSeatsError,
)

router = APIRouter(prefix="/api/events", tags=["Bookings"])
booking_management_router = APIRouter(prefix="/api/bookings", tags=["Bookings"])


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


@booking_management_router.get(
    "/me",
    response_model=list[BookingHistoryItemResponse],
    status_code=status.HTTP_200_OK,
)
def list_my_bookings(
    current_user: User = Depends(get_current_user),
    connection: sqlite3.Connection = Depends(get_db),
) -> list[BookingHistoryItemResponse]:
    """Return the authenticated user's booking history ordered newest first."""
    items = booking_service.get_user_bookings(connection, user_id=current_user.id)
    return [BookingHistoryItemResponse.from_history_item(item) for item in items]


@booking_management_router.post(
    "/{booking_id}/cancel",
    response_model=BookingResponse,
    status_code=status.HTTP_200_OK,
)
def cancel_my_booking(
    booking_id: int,
    current_user: User = Depends(get_current_user),
    connection: sqlite3.Connection = Depends(get_db),
) -> BookingResponse:
    """Cancel an authenticated user's confirmed booking and restore seats."""
    try:
        booking = booking_service.cancel_booking(
            connection,
            booking_id=booking_id,
            user_id=current_user.id,
        )
    except BookingOwnershipError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    except (BookingNotFoundError, BookingEventNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except (BookingAlreadyCancelledError, EventAlreadyStartedError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    return BookingResponse.from_booking(booking)
