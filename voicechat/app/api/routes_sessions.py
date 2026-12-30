from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_store
from app.models import Message, Session
from app.store.db import SessionStore

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


@router.get("", response_model=list[Session])
def list_sessions(store: SessionStore = Depends(get_store)):
    return store.list_sessions()


@router.get("/{session_id}/messages", response_model=list[Message])
def list_messages(session_id: str, store: SessionStore = Depends(get_store)):
    if store.get_session(session_id) is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    return store.list_messages(session_id)


@router.delete("/{session_id}", status_code=204)
def delete_session(session_id: str, store: SessionStore = Depends(get_store)):
    if not store.delete_session(session_id):
        raise HTTPException(status_code=404, detail="会话不存在")
