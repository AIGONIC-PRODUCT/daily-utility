from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import User
from app.core.security import decode_access_token

AUTH_COOKIE_NAME = "daily_utility_token"

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)
optional_oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


def _extract_token(bearer_token: str | None, request: Request | None) -> str:
    candidate = (bearer_token or "").strip()
    if candidate and candidate.lower() not in {"null", "undefined"}:
        return candidate
    if request is not None:
        cookie_token = (request.cookies.get(AUTH_COOKIE_NAME) or "").strip()
        if cookie_token and cookie_token.lower() not in {"null", "undefined"}:
            return cookie_token
    return ""


def get_current_user(
    request: Request,
    token: str | None = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    resolved_token = _extract_token(token, request)
    if not resolved_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_access_token(resolved_token)
    user = db.get(User, payload["sub"])
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account is unavailable")
    return user


def get_optional_user(
    request: Request,
    token: str | None = Depends(optional_oauth2_scheme),
    db: Session = Depends(get_db),
) -> User | None:
    resolved_token = _extract_token(token, request)
    if not resolved_token:
        return None
    payload = decode_access_token(resolved_token)
    user = db.get(User, payload["sub"])
    if not user or not user.is_active:
        return None
    return user


def require_roles(*roles: str):
    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have access to this operation")
        return user
    return dependency
