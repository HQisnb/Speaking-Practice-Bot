from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_store
from app.models import Persona, PersonaForm
from app.store.db import SessionStore

router = APIRouter(prefix="/api/personas", tags=["personas"])


@router.get("", response_model=list[Persona])
def list_personas(store: SessionStore = Depends(get_store)):
    return store.list_personas()


@router.post("", response_model=Persona, status_code=201)
def create_persona(form: PersonaForm, store: SessionStore = Depends(get_store)):
    return store.create_persona(form)


@router.put("/{persona_id}", response_model=Persona)
def update_persona(persona_id: str, form: PersonaForm, store: SessionStore = Depends(get_store)):
    if (persona := store.update_persona(persona_id, form)) is None:
        raise HTTPException(status_code=404, detail="角色不存在")
    return persona


@router.delete("/{persona_id}", status_code=204)
def delete_persona(persona_id: str, store: SessionStore = Depends(get_store)):
    if not store.delete_persona(persona_id):
        raise HTTPException(status_code=404, detail="角色不存在")
