from typing import Literal

from pydantic import BaseModel, Field

Gender = Literal["female", "male"]


class PersonaForm(BaseModel):
    """聊天风格：只管怎么聊，和语言、声音无关，可以随意搭配。"""

    name: str = Field(min_length=1, max_length=50)
    prompt: str = ""
    rate: str = "+0%"
    pitch: str = "+0Hz"
    volume: str = "+0%"
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_sentences: int = Field(default=3, ge=1, le=10)
    speaks_first: bool = True


class Persona(PersonaForm):
    id: str
    created_at: str | None = None
    updated_at: str | None = None


class Message(BaseModel):
    id: int
    session_id: str
    role: str
    content: str
    interrupted: bool = False
    created_at: str


class Session(BaseModel):
    id: str
    persona_id: str | None = None
    persona_name: str = ""
    language: str = ""
    voice: Gender = "female"
    title: str = ""
    started_at: str
    ended_at: str | None = None


class Transcript(BaseModel):
    text: str


class PhraseForm(BaseModel):
    text: str = Field(min_length=1, max_length=300)


class Phrase(BaseModel):
    text: str


class ReviewTip(BaseModel):
    said: str
    better: str
    why: str = ""


class Review(BaseModel):
    good: str = ""
    tips: list[ReviewTip] = []


class Voice(BaseModel):
    language: str
    gender: Gender
    name: str
