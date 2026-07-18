"""JWT-based email + password auth helpers."""
from __future__ import annotations
import os
import bcrypt
import jwt
from datetime import datetime, timezone, timedelta
from fastapi import HTTPException, Request

JWT_ALG = "HS256"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode(), hashed.encode())
    except Exception:
        return False


def jwt_secret() -> str:
    return os.environ.get("JWT_SECRET", "dev-secret-change-me")


def create_access_token(user_id: str, email: str, role: str = "user") -> str:
    payload = {
        "sub": user_id,
        "email": email,
        "role": role,
        "exp": datetime.now(timezone.utc) + timedelta(days=7),
        "type": "access",
    }
    return jwt.encode(payload, jwt_secret(), algorithm=JWT_ALG)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, jwt_secret(), algorithms=[JWT_ALG])
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Invalid token")


async def current_user(request: Request, db) -> dict:
    auth = request.headers.get("Authorization", "")
    token = auth[7:] if auth.startswith("Bearer ") else request.cookies.get("access_token", "")
    if not token:
        raise HTTPException(401, "Not authenticated")
    payload = decode_token(token)
    user = await db.users.find_one({"id": payload["sub"]}, {"_id": 0, "password_hash": 0})
    if not user:
        raise HTTPException(401, "User not found")
    return user


def is_subscribed(user: dict) -> bool:
    """Check if user has active subscription OR is in trial OR is admin."""
    if user.get("role") == "admin":
        return True
    if user.get("subscription_active"):
        end = user.get("subscription_end_at")
        if end:
            try:
                if datetime.fromisoformat(end.replace("Z", "+00:00")) > datetime.now(timezone.utc):
                    return True
            except Exception:
                pass
    trial_end = user.get("trial_ends_at")
    if trial_end:
        try:
            if datetime.fromisoformat(trial_end.replace("Z", "+00:00")) > datetime.now(timezone.utc):
                return True
        except Exception:
            pass
    return False


async def require_subscription(user: dict):
    if not is_subscribed(user):
        raise HTTPException(402, "Subscription required. Please subscribe to continue.")
