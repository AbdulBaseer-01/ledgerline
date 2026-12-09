from dataclasses import dataclass

from fastapi import Depends, HTTPException, Query
from sqlalchemy.orm import Session

from .db import get_db
from .models import User
from .security import current_user


@dataclass
class Pagination:
    page: int
    page_size: int

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


def pagination(page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=500)) -> Pagination:
    return Pagination(page, page_size)


def get_or_404(db: Session, model, obj_id: int, label: str | None = None):
    obj = db.get(model, obj_id)
    if obj is None:
        raise HTTPException(404, f"{label or model.__name__} {obj_id} not found")
    return obj


DB = Depends(get_db)
CurrentUser = Depends(current_user)

__all__ = ["DB", "CurrentUser", "Pagination", "pagination", "get_or_404", "User"]
