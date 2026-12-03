from collections.abc import Generator
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from stockflow.models import User
from stockflow.security import read_token

oauth2 = OAuth2PasswordBearer(tokenUrl="/auth/token")


def get_db(request: Request) -> Generator[Session, None, None]:
    with request.app.state.sessions() as session:
        try:
            yield session
        finally:
            session.rollback()


DB = Annotated[Session, Depends(get_db)]


def current_user(request: Request, db: DB, token: Annotated[str, Depends(oauth2)]) -> User:
    error = HTTPException(
        401, "Invalid or expired credentials", headers={"WWW-Authenticate": "Bearer"}
    )
    try:
        user_id = read_token(token, request.app.state.settings)
    except jwt.InvalidTokenError as exc:
        raise error from exc
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise error
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def managers(user: CurrentUser) -> User:
    if user.role not in {"admin", "staff"}:
        raise HTTPException(403, "Admin or staff role required")
    return user


def admins(user: CurrentUser) -> User:
    if user.role != "admin":
        raise HTTPException(403, "Admin role required")
    return user


Manager = Annotated[User, Depends(managers)]
Admin = Annotated[User, Depends(admins)]
