from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import get_current_user, require_role
from app.models import Notification, OutboundMessage, User, UserRole
from app.schemas.notification import NotificationRead, OutboundMessageRead, UnreadCount

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=list[NotificationRead])
def list_notifications(
    unread_only: bool = Query(False),
    limit: int = Query(50, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[NotificationRead]:
    q = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        q = q.where(Notification.read_at.is_(None))
    q = q.order_by(Notification.created_at.desc()).limit(limit)
    rows = db.execute(q).scalars().all()
    return [NotificationRead.model_validate(r) for r in rows]


@router.get("/unread-count", response_model=UnreadCount)
def unread_count(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> UnreadCount:
    count = db.execute(
        select(func.count(Notification.id)).where(
            Notification.user_id == user.id, Notification.read_at.is_(None)
        )
    ).scalar_one()
    return UnreadCount(unread=int(count or 0))


@router.post("/{notification_id}/read", response_model=NotificationRead)
def mark_read(
    notification_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> NotificationRead:
    n = db.get(Notification, notification_id)
    if not n or n.user_id != user.id:
        raise HTTPException(status_code=404, detail="Notification not found")
    if n.read_at is None:
        n.read_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(n)
    return NotificationRead.model_validate(n)


@router.post("/read-all", status_code=status.HTTP_204_NO_CONTENT)
def mark_all_read(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    db.query(Notification).filter(
        Notification.user_id == user.id, Notification.read_at.is_(None)
    ).update({Notification.read_at: datetime.now(timezone.utc)}, synchronize_session=False)
    db.commit()


# --- WhatsApp / SMS delivery log (Admin & Head Office) -----------------------


@router.get("/delivery-log", response_model=list[OutboundMessageRead])
def delivery_log(
    order_id: int | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(100, le=500),
    db: Session = Depends(get_db),
    _user: User = Depends(require_role(UserRole.ADMIN, UserRole.HEAD_OFFICE)),
) -> list[OutboundMessageRead]:
    """Latest WhatsApp / SMS alerts with their delivery status."""
    q = select(OutboundMessage)
    if order_id is not None:
        q = q.where(OutboundMessage.order_id == order_id)
    if status_filter:
        q = q.where(OutboundMessage.status == status_filter)
    q = q.order_by(OutboundMessage.id.desc()).limit(limit)
    rows = db.execute(q).scalars().all()
    users = {u.id: u.name for u in db.execute(select(User)).scalars()} if rows else {}
    out = []
    for r in rows:
        item = OutboundMessageRead.model_validate(r)
        item.user_name = users.get(r.user_id)
        out.append(item)
    return out
