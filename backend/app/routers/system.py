"""Notifications and settings."""

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..deps import DB, CurrentUser, get_or_404
from ..models import Notification
from ..schemas import NotificationOut, SettingsIn
from ..services import settings as settings_svc

router = APIRouter(tags=["system"], dependencies=[CurrentUser])


@router.get("/notifications")
def list_notifications(unread_only: bool = False, limit: int = Query(30, ge=1, le=200), db: Session = DB):
    stmt = select(Notification).order_by(Notification.id.desc()).limit(limit)
    if unread_only:
        stmt = stmt.where(Notification.is_read.is_(False))
    unread = db.scalar(select(func.count()).select_from(Notification).where(Notification.is_read.is_(False)))
    return {"items": [NotificationOut.model_validate(n) for n in db.scalars(stmt).all()], "unread": unread}


@router.post("/notifications/{notification_id}/read", response_model=NotificationOut)
def mark_read(notification_id: int, db: Session = DB):
    n = get_or_404(db, Notification, notification_id, "Notification")
    n.is_read = True
    db.commit()
    return n


@router.post("/notifications/read-all")
def mark_all_read(db: Session = DB):
    res = db.execute(update(Notification).where(Notification.is_read.is_(False)).values(is_read=True))
    db.commit()
    return {"updated": res.rowcount}


@router.get("/settings")
def get_settings_(db: Session = DB):
    return settings_svc.get_all(db)


@router.put("/settings")
def put_settings(body: SettingsIn, db: Session = DB):
    values = body.model_dump(exclude_none=True)
    if "business_date" in values:
        values["business_date"] = values["business_date"].isoformat()
    if not values:
        raise HTTPException(422, "no settings provided")
    changed_date = "business_date" in values and values["business_date"] != settings_svc.get(db, "business_date")
    result = settings_svc.update(db, values)
    db.commit()
    if changed_date:
        # forecasts start at the business date, so regenerate them for the new date
        from ..services import forecasting as fc_svc
        fc_svc.generate_run(db)
        db.commit()
    return result
