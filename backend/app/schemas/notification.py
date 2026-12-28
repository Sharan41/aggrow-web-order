from datetime import datetime

from pydantic import BaseModel

from app.models.notification import NotificationType


class NotificationRead(BaseModel):
    id: int
    user_id: int
    order_id: int | None = None
    type: NotificationType
    message: str
    read_at: datetime | None
    created_at: datetime

    class Config:
        from_attributes = True


class UnreadCount(BaseModel):
    unread: int


class OutboundMessageRead(BaseModel):
    id: int
    channel: str
    provider: str
    event: str
    template: str | None = None
    user_id: int | None = None
    user_name: str | None = None
    order_id: int | None = None
    to_number: str
    status: str
    provider_message_id: str | None = None
    error_code: str | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True
