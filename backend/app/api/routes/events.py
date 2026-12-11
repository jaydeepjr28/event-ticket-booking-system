import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.dependencies.auth import require_admin
from app.dependencies.db import get_db
from app.models.user import User
from app.schemas.event import (
    AddSeatsRequest,
    DeleteEventResponse,
    EventCreateRequest,
    EventResponse,
    EventUpdateRequest,
)
from app.services import event_service
from app.services.event_service import (
    EventCodeConflictError,
    EventHasBookingsError,
    EventNotFoundError,
    InvalidSearchFilterError,
)

router = APIRouter(prefix="/api/events", tags=["Events"])


@router.post("", response_model=EventResponse, status_code=status.HTTP_201_CREATED)
def create_event(
    payload: EventCreateRequest,
    _: User = Depends(require_admin),
    connection: sqlite3.Connection = Depends(get_db),
) -> EventResponse:
    """Create a new event (admin only)."""
    try:
        event = event_service.create_event(connection, payload)
    except EventCodeConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    return EventResponse.from_event(event)


@router.get("", response_model=list[EventResponse], status_code=status.HTTP_200_OK)
def list_upcoming_events(
    connection: sqlite3.Connection = Depends(get_db),
) -> list[EventResponse]:
    """List upcoming events whose start date/time has not yet passed."""
    events = event_service.list_upcoming_events(connection)
    return [EventResponse.from_event(event) for event in events]


@router.get("/search", response_model=list[EventResponse], status_code=status.HTTP_200_OK)
def search_events(
    name: str | None = Query(default=None, description="Partial, case-insensitive event name match"),
    venue: str | None = Query(default=None, description="Partial, case-insensitive venue match"),
    category: str | None = Query(default=None, description="Partial, case-insensitive category match"),
    start_date: str | None = Query(default=None, description="Inclusive start date or ISO datetime"),
    end_date: str | None = Query(default=None, description="Inclusive end date or ISO datetime"),
    min_price_paise: int | None = Query(default=None, ge=0, description="Minimum ticket price in paise"),
    max_price_paise: int | None = Query(default=None, ge=0, description="Maximum ticket price in paise"),
    connection: sqlite3.Connection = Depends(get_db),
) -> list[EventResponse]:
    """Search and filter events using optional parameterized query filters."""
    try:
        events = event_service.search_events(
            connection,
            name=name,
            venue=venue,
            category=category,
            start_date=start_date,
            end_date=end_date,
            min_price_paise=min_price_paise,
            max_price_paise=max_price_paise,
        )
    except InvalidSearchFilterError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    return [EventResponse.from_event(event) for event in events]


@router.put("/{event_id}", response_model=EventResponse, status_code=status.HTTP_200_OK)
def update_event(
    event_id: int,
    payload: EventUpdateRequest,
    _: User = Depends(require_admin),
    connection: sqlite3.Connection = Depends(get_db),
) -> EventResponse:
    """Update supported event fields (admin only). Omitted fields remain unchanged."""
    try:
        event = event_service.update_event(connection, event_id, payload)
    except EventNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except EventCodeConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    return EventResponse.from_event(event)


@router.delete("/{event_id}", response_model=DeleteEventResponse, status_code=status.HTTP_200_OK)
def delete_event(
    event_id: int,
    _: User = Depends(require_admin),
    connection: sqlite3.Connection = Depends(get_db),
) -> DeleteEventResponse:
    """Delete an event if it has no referencing bookings (admin only)."""
    try:
        event_service.delete_event(connection, event_id)
    except EventNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except EventHasBookingsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    return DeleteEventResponse(message="Event deleted successfully", id=event_id)


@router.post("/{event_id}/add-seats", response_model=EventResponse, status_code=status.HTTP_200_OK)
def add_event_seats(
    event_id: int,
    payload: AddSeatsRequest,
    _: User = Depends(require_admin),
    connection: sqlite3.Connection = Depends(get_db),
) -> EventResponse:
    """Increase an event's available seat count (admin only)."""
    try:
        event = event_service.add_seats(connection, event_id, payload)
    except EventNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    return EventResponse.from_event(event)
