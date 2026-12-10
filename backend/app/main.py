from fastapi import FastAPI

app = FastAPI(
    title="Event Ticket Booking System",
    description="App for managing events ticket bookings",
    version="1.0.0"
)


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