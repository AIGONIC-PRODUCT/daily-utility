from fastapi import APIRouter
from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import _aware, _booking_data, _check_otp, _event, _get_booking, _issue_invoice, _notify, _notify_agency, _seed, _send_otp_sms, _service_data, _token_response, _user_data

router = APIRouter()

@router.get(f"{settings.api_prefix}/notifications")
def notifications(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.scalars(select(Notification).where(Notification.user_id == user.id).order_by(Notification.created_at.desc()).limit(100)).all()
    return [{"id": row.id, "title": row.title, "message": row.message, "kind": row.kind, "booking_id": row.booking_id, "read": row.read_at is not None, "created_at": row.created_at} for row in rows]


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
    rows = db.scalars(
        select(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))
    ).all()
    marked_at = now_utc()
    for row in rows:
        row.read_at = marked_at
    db.commit()
    return {"updated": len(rows)}
