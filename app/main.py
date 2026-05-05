from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.responses import HTMLResponse
import uvicorn
import asyncio
from contextlib import asynccontextmanager

from .core.config import settings
from .api import auth, tourist, websocket
from .services.notification_service import notification_service


async def _run_cleanup():
    """Periodic DB cleanup: removes expired tokens, sessions, OTPs, old login attempts."""
    from .core.database import SessionLocal
    from .services.auth_service import AuthService

    while True:
        await asyncio.sleep(3600)  # every hour
        db = SessionLocal()
        try:
            result = AuthService(db).cleanup_expired_records()
            print(f"[cleanup] {result}")
        except Exception as exc:
            print(f"[cleanup] error: {exc}")
        finally:
            db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await notification_service.init_redis()
    asyncio.create_task(_run_cleanup())
    yield

app = FastAPI(
    title="Smart Tourist Safety Monitoring System",
    description="Backend API for Smart Tourist Safety Monitoring & Incident Response System",
    version="1.0.0",
    lifespan=lifespan
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],  # Frontend URLs
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Exception handler
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={"detail": f"Internal server error: {str(exc)}"}
    )

# Health check
@app.get("/")
async def root():
    return {
        "message": "Smart Tourist Safety Monitoring System API",
        "version": "1.0.0",
        "status": "running"
    }

@app.get("/health")
async def health_check():
    return {"status": "healthy", "environment": settings.ENVIRONMENT}


@app.get("/privacy", response_class=HTMLResponse, include_in_schema=False)
async def privacy_page():
    from pathlib import Path
    p = Path(__file__).resolve().parent / "static" / "privacy.html"
    return HTMLResponse(p.read_text(encoding="utf-8"))


@app.get("/terms", response_class=HTMLResponse, include_in_schema=False)
async def terms_page():
    from pathlib import Path
    p = Path(__file__).resolve().parent / "static" / "terms.html"
    return HTMLResponse(p.read_text(encoding="utf-8"))

# Include routers
app.include_router(auth.router, prefix="/api/v1")
app.include_router(tourist.router, prefix="/api/v1")
app.include_router(websocket.router, prefix="/api/v1")

# Mock data seeding endpoint (for development)
@app.post("/api/v1/seed-data")
async def seed_mock_data():
    """Seed database with mock data for testing"""
    from .core.database import SessionLocal
    from .models.user import User, Tourist
    from .core.security import get_password_hash
    
    db = SessionLocal()
    
    try:
        test_users = [
            {
                "email": "tourist@test.com",
                "name": "John Doe",
                "phone_number": "+911234567890",
                "age": 29,
                "country": "India",
                "password": "Pass@1234Safe"
            }
        ]
        
        for user_data in test_users:
            existing_user = db.query(User).filter(User.email == user_data["email"]).first()
            if not existing_user:
                try:
                    hp = get_password_hash(user_data["password"])
                except ValueError as e:
                    db.rollback()
                    return {"error": f"Failed to seed data: {str(e)}"}

                user = User(
                    email=user_data["email"],
                    name=user_data["name"],
                    phone_number=user_data["phone_number"],
                    age=user_data["age"],
                    country=user_data["country"],
                    role="traveler",
                    hashed_password=hp
                )
                db.add(user)
                db.commit()
                db.refresh(user)

                tourist = Tourist(
                    user_id=user.id,
                    digital_id="DID-001-2024",
                    kyc_status="verified",
                    safety_score=8.0
                )
                db.add(tourist)
        
        db.commit()
        return {"message": "Mock data seeded successfully"}
        
    except Exception as e:
        db.rollback()
        return {"error": f"Failed to seed data: {str(e)}"}
    finally:
        db.close()

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=True if settings.ENVIRONMENT == "development" else False
    )