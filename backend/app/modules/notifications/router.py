from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool
import asyncio
import time
from uuid import uuid4
from sqlalchemy.orm import Session
from app.db.session import get_db
from app.db.session import SessionLocal
from app.modules.auth.dependencies import require_active_verified_user
from app.modules.auth.repository import AuthRepository
from app.modules.auth.service import is_profile_completed
from app.core.security import decode_token
from app.modules.users.models import User
from app.modules.auth.schemas import MessageResponse
from app.modules.notifications.schemas import NotificationResponse
from app.modules.notifications import application
from app.modules.notifications.realtime import RealtimeHub
from app.modules.notifications.events import RealtimeEvent
from app.modules.posts import domain as post_domain
from app.modules.posts.repository import PostRepository
from app.core.config import settings

router = APIRouter(prefix='', tags=['Users'])

@router.get('/users/me/notifications', response_model=list[NotificationResponse])
def get_my_notifications(
    unread_only: bool = Query(default=False), after_id: int | None = Query(default=None, ge=0),
    limit: int | None = Query(default=None, ge=1, le=100),
    current_user: User = Depends(require_active_verified_user), db: Session = Depends(get_db),
):
    return application.get_my_notifications(unread_only, current_user, db, after_id, limit)


@router.get('/users/me/notifications/unread-count')
def get_unread_count(current_user: User = Depends(require_active_verified_user), db: Session = Depends(get_db)):
    return application.get_unread_count(current_user, db)


@router.post('/users/me/notifications/{notification_id}/read', response_model=NotificationResponse)
def mark_notification_read(notification_id: int, current_user: User=Depends(require_active_verified_user), db: Session=Depends(get_db)):
    return application.mark_notification_read(notification_id=notification_id, current_user=current_user, db=db)


@router.post('/users/me/notifications/read-all')
def mark_all_notifications_read(current_user: User = Depends(require_active_verified_user), db: Session = Depends(get_db)):
    return application.mark_all_notifications_read(current_user=current_user, db=db)


@router.delete('/users/me/notifications/{notification_id}', response_model=MessageResponse)
def delete_read_notification(notification_id: int, current_user: User=Depends(require_active_verified_user), db: Session=Depends(get_db)):
    return application.delete_read_notification(notification_id=notification_id, current_user=current_user, db=db)


def _websocket_user(websocket: WebSocket) -> tuple[User, float] | None:
    protocols = websocket.scope.get('subprotocols', [])
    if len(protocols) < 3 or protocols[0] != 'uitconnect.notifications.v1' or protocols[1].lower() != 'bearer':
        return None
    try:
        payload = decode_token(protocols[2])
    except ValueError:
        return None
    if payload.get('type') != 'access' or not payload.get('sub'):
        return None
    try:
        expires_at = float(payload['exp'])
    except (KeyError, TypeError, ValueError):
        return None
    db = SessionLocal()
    try:
        user = AuthRepository(db).find_user(str(payload['sub']))
        if not user or user.status.lower() != 'active' or not is_profile_completed(user):
            return None
        return user, expires_at
    finally:
        db.close()


@router.websocket('/ws/notifications')
async def notifications_websocket(websocket: WebSocket):
    origin = websocket.headers.get('origin')
    if origin and origin.rstrip('/') not in {item.rstrip('/') for item in settings.cors_allowed_origins}:
        await websocket.close(code=4403, reason='Origin is not allowed.')
        return
    protocols = websocket.scope.get('subprotocols', [])
    if not protocols or protocols[0] != 'uitconnect.notifications.v1':
        await websocket.close(code=4401, reason='Realtime subprotocol is required.')
        return
    authenticated = await run_in_threadpool(_websocket_user, websocket)
    if authenticated is None:
        await websocket.accept(subprotocol='uitconnect.notifications.v1')
        await websocket.close(code=4401, reason='Valid active-user access token required.')
        return
    user, token_expires_at = authenticated
    hub: RealtimeHub = websocket.app.state.realtime_hub
    await hub.connect(websocket, user.id)
    last_client_message = asyncio.get_running_loop().time()
    last_user_check = last_client_message
    try:
        while True:
            try:
                message = await asyncio.wait_for(
                    websocket.receive_json(), timeout=settings.websocket_heartbeat_seconds
                )
                last_client_message = asyncio.get_running_loop().time()
            except asyncio.TimeoutError:
                now = asyncio.get_running_loop().time()
                if token_expires_at <= time.time():
                    await websocket.close(code=4401, reason='Access token expired.')
                    break
                if now - last_user_check >= 60:
                    db = SessionLocal()
                    try:
                        current = AuthRepository(db).find_user(user.id)
                        if not current or current.status.lower() != 'active':
                            await websocket.close(code=4403, reason='User is no longer active.')
                            break
                    finally:
                        db.close()
                    last_user_check = now
                if now - last_client_message >= settings.websocket_client_timeout_seconds:
                    await websocket.close(code=4408, reason='Heartbeat timeout.')
                    break
                await websocket.send_json(RealtimeEvent(
                    event_id=f"server-ping:{uuid4()}", event="server.ping", data={}
                ).model_dump(mode='json'))
                continue

            message_type = message.get('type') if isinstance(message, dict) else None
            if message_type in {'pong', 'ping'}:
                if message_type == 'ping':
                    await websocket.send_json(RealtimeEvent(
                        event_id=f"server-pong:{uuid4()}", event="server.pong", data={}
                    ).model_dump(mode='json'))
                continue
            if message_type == 'subscribe_post':
                try:
                    post_id = int(message.get('post_id'))
                except (TypeError, ValueError):
                    await websocket.send_json({"event": "error", "data": {"detail": "Invalid post_id."}})
                    continue
                allowed = await run_in_threadpool(_can_subscribe_to_post, user, post_id)
                if not allowed:
                    await websocket.send_json({"event": "error", "data": {"detail": "Post subscription is not allowed."}})
                    continue
                await hub.subscribe(websocket, f'post:{post_id}')
                await websocket.send_json(RealtimeEvent(
                    event_id=f"subscribed:{post_id}", event="subscription.ready", data={"post_id": post_id}
                ).model_dump(mode='json'))
            elif message_type == 'unsubscribe_post':
                try:
                    post_id = int(message.get('post_id'))
                except (TypeError, ValueError):
                    continue
                await hub.unsubscribe(websocket, f'post:{post_id}')
    except WebSocketDisconnect:
        pass
    finally:
        await hub.disconnect(websocket)


def _can_subscribe_to_post(user: User, post_id: int) -> bool:
    db = SessionLocal()
    try:
        post = PostRepository(db).get(post_id)
        if post is None:
            return False
        post_domain.require_visible(post, user)
        return True
    finally:
        db.close()
