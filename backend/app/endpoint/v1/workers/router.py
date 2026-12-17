from fastapi import APIRouter
from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import _bookings_data, _user_data

router = APIRouter()

@router.get(f"{settings.api_prefix}/worker/documents")
def worker_documents(db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    rows = db.scalars(select(WorkerDocument).where(WorkerDocument.worker_id == worker.id).order_by(WorkerDocument.created_at.desc())).all()
    return [{"id": row.id, "filename": row.filename, "content_type": row.content_type, "created_at": row.created_at} for row in rows]


@router.get(f"{settings.api_prefix}/worker/dashboard")
def worker_dashboard(db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    profile = db.get(WorkerProfile, worker.id)
    offered_ids = select(BookingOffer.booking_id).join(
        WorkerProfile, WorkerProfile.user_id == BookingOffer.worker_id
    ).where(
        BookingOffer.worker_id == worker.id,
        BookingOffer.status == "pending",
        WorkerProfile.is_available.is_(True),
    )
    bookings = db.scalars(
        select(Booking)
        .where(or_(Booking.worker_id == worker.id, Booking.id.in_(offered_ids)))
        .order_by(Booking.scheduled_at)
    ).all()
    counts = {state: sum(1 for b in bookings if b.status == state) for state in ["assigned", "accepted", "on_the_way", "arrived", "in_progress", "completed", "closed"]}
    completed_ids = [b.id for b in bookings if b.status in {"completed", "closed"}]
    earnings = float(
        db.scalar(
            select(func.coalesce(func.sum(Invoice.total_amount), 0)).where(
                Invoice.booking_id.in_(completed_ids),
                Invoice.payment_status == "paid",
            )
        ) or 0
    ) if completed_ids else 0.0
    review_average = db.scalar(select(func.avg(Review.rating)).where(Review.worker_id == worker.id))
    review_count = db.scalar(select(func.count(Review.id)).where(Review.worker_id == worker.id)) or 0
    return {"worker": _user_data(worker, db), "verification_status": profile.verification_status if profile else "Pending", "counts": counts, "earnings_completed": earnings, "average_rating": round(float(review_average), 1) if review_average is not None else None, "review_count": review_count, "is_available": profile.is_available if profile else False, "jobs": _bookings_data(db, bookings)}


@router.post(f"{settings.api_prefix}/worker/document", status_code=201)
async def upload_worker_document(file: UploadFile = File(...), db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    suffix = Path(file.filename or "").suffix.lower()
    expected = ALLOWED_DOCUMENT_TYPES.get(suffix)
    if not expected or file.content_type != expected[0]:
        raise HTTPException(status_code=415, detail="Upload a PDF, JPG or PNG identity document")
    content = await file.read(settings.max_upload_bytes + 1)
    if not content or len(content) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="Identity documents must be 5 MB or smaller")
    if not content.startswith(expected[1]):
        raise HTTPException(status_code=415, detail="The uploaded file content does not match its file type")
    filename = f"{worker.id}-{token_hex(12)}{suffix}"
    path = Path(settings.upload_dir).resolve() / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    row = WorkerDocument(worker_id=worker.id, filename=Path(file.filename or filename).name[:255], storage_path=filename, content_type=expected[0])
    db.add(row)
    db.commit()
    return {"id": row.id, "filename": row.filename, "content_type": row.content_type, "created_at": row.created_at}


@router.delete(f"{settings.api_prefix}/worker/documents/{{document_id}}", status_code=204)
def delete_worker_document(document_id: str, db: Session = Depends(get_db), worker: User = Depends(require_roles("worker"))):
    document = db.get(WorkerDocument, document_id)
    if not document or document.worker_id != worker.id:
        raise HTTPException(status_code=404, detail="Document not found")
    path = Path(settings.upload_dir).resolve() / Path(document.storage_path).name
    if path.exists():
        path.unlink()
    db.delete(document)
    db.commit()
