from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes.auth import router as auth_router
from app.api.routes.bookings import (
    booking_management_router,
    router as bookings_router,
)
from app.api.routes.events import router as events_router
from app.core.config import get_settings
from app.db.init_db import initialize_database


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database(get_settings().database_path)
    yield


app = FastAPI(
    title="Event Ticket Booking System",
    description="App for managing events ticket bookings",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(auth_router)
app.include_router(events_router)
app.include_router(bookings_router)
app.include_router(booking_management_router)


@app.get("/")
def root():
    return {
        "message": "Event Ticket Booking System API"
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy"
    }
