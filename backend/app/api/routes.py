"""Version 1 API routes."""

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jwt import InvalidTokenError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.core.rate_limit import rate_limit_dependency
from app.db.session import get_db
from app.models import User
from app.repositories.user_repository import (
    create_user,
    get_user_by_email,
    get_user_by_id,
    get_user_by_username,
)
from app.schemas.auth import AccessTokenResponse
from app.schemas.user import UserRegistration, UserResponse


router = APIRouter(prefix="/api/v1", tags=["Health"])
oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl="/api/v1/auth/login",
    auto_error=False,
)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )


@router.get("/health")
def health_check() -> dict[str, str]:
    """Report that the API process is responding (does not check PostgreSQL)."""

    return {"status": "ok", "application": get_settings().app_name}


@router.post(
    "/auth/login",
    response_model=AccessTokenResponse,
    tags=["Authentication"],
    dependencies=[rate_limit_dependency("login")],
)
def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
) -> AccessTokenResponse:
    """Authenticate by username or email and return a bearer token."""

    user = get_user_by_username(db, form_data.username)
    if user is None:
        user = get_user_by_email(db, form_data.username)

    stored_hash = user.hashed_password if user is not None else None
    password_is_valid = verify_password(form_data.password, stored_hash)
    if user is None or not password_is_valid or not user.is_active:
        raise _unauthorized()

    return AccessTokenResponse(
        access_token=create_access_token(str(user.id)),
        token_type="bearer",
    )


def get_current_authenticated_user(
    token: str | None = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Resolve an active user from a verified bearer access token."""

    if not token:
        raise _unauthorized()

    try:
        payload = decode_access_token(token)
        user_id = int(payload["sub"])
    except (InvalidTokenError, KeyError, TypeError, ValueError):
        raise _unauthorized() from None

    user = get_user_by_id(db, user_id)
    if user is None or not user.is_active:
        raise _unauthorized()
    return user


@router.get(
    "/users/me",
    response_model=UserResponse,
    tags=["Users"],
)
def read_current_user(
    current_user: User = Depends(get_current_authenticated_user),
) -> UserResponse:
    """Return the authenticated user's safe profile fields."""

    return UserResponse.model_validate(current_user)


def _is_unique_violation(error: IntegrityError) -> bool:
    """Identify a PostgreSQL unique-constraint violation without parsing text."""

    original_error = error.orig
    diagnostic = getattr(original_error, "diag", None)
    sqlstate = (
        getattr(diagnostic, "sqlstate", None)
        or getattr(original_error, "sqlstate", None)
        or getattr(original_error, "pgcode", None)
    )
    return sqlstate == "23505"


@router.post(
    "/users",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Users"],
    dependencies=[rate_limit_dependency("registration")],
)
def register_user(
    registration: UserRegistration,
    db: Session = Depends(get_db),
) -> UserResponse:
    """Create a user account and return only its safe public fields."""

    try:
        if (
            get_user_by_username(db, registration.username) is not None
            or get_user_by_email(db, str(registration.email)) is not None
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A user with that username or email already exists.",
            )

        user = create_user(
            db,
            username=registration.username,
            email=str(registration.email),
            hashed_password=hash_password(registration.password),
            full_name=registration.full_name,
        )
        db.refresh(user)
        response = UserResponse.model_validate(user)
        db.commit()
        return response
    except IntegrityError as error:
        db.rollback()
        if _is_unique_violation(error):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A user with that username or email already exists.",
            ) from None
        raise
    except Exception:
        db.rollback()
        raise
