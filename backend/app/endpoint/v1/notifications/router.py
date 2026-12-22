from fastapi import APIRouter
from sqlalchemy import or_

from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import (
    CUSTOMER_ALLOWED_BOOKING_NOTIFICATION_TITLES,
    _aware, _booking_data, _check_otp, _event, _get_booking, _issue_invoice, _notify, _notify_agency, _seed, _send_otp_sms, _service_data, _token_response, _user_data,
)

router = APIRouter()

_APPROVED_CUSTOMER_TITLES_CANONICAL = {
    title.lower(): title for title in CUSTOMER_ALLOWED_BOOKING_NOTIFICATION_TITLES
}
_HIDDEN_CUSTOMER_KINDS = ("booking", "payment", "invoice")


def _customer_visible_filter():
    return or_(
        Notification.kind.notin_(_HIDDEN_CUSTOMER_KINDS),
        func.lower(Notification.title).in_(list(_APPROVED_CUSTOMER_TITLES_CANONICAL.keys())),
    )


@router.get(f"{settings.api_prefix}/notifications")
def notifications(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    stmt = select(Notification).where(Notification.user_id == user.id)
    if user.role == "customer":
        stmt = stmt.where(_customer_visible_filter())
    rows = db.scalars(stmt.order_by(Notification.created_at.desc()).limit(100)).all()
    return [
        {
            "id": row.id,
            "title": _APPROVED_CUSTOMER_TITLES_CANONICAL.get(row.title.lower(), row.title) if user.role == "customer" else row.title,
            "message": row.message,
            "kind": row.kind,
            "booking_id": row.booking_id,
            "read": row.read_at is not None,
            "created_at": row.created_at,
        }
        for row in rows
    ]


@router.patch(f"{settings.api_prefix}/notifications/{{notification_id}}/read")
def mark_notification_read(notification_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = db.get(Notification, notification_id)
    if not row or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="Notification not found")
    row.read_at = now_utc()
    db.commit()
    return {"id": row.id, "read": True}


@router.patch(f"{settings.api_prefix}/notifications/read-all")
def mark_all_notifications_read(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    stmt = select(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))
    if user.role == "customer":
        stmt = stmt.where(_customer_visible_filter())
    rows = db.scalars(stmt).all()
    marked_at = now_utc()
    for row in rows:
        row.read_at = marked_at
    db.commit()
    return {"updated": len(rows)}
