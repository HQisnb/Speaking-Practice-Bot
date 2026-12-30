from pydantic import BaseModel, Field


class Persona(BaseModel):
    id: str
    name: str
    description: str = ""
    style: str = ""
    habits: str = ""
    rules: str = ""
    language: str = "zh"
    voice_id: str = ""
    rate: str = "+0%"
    pitch: str = "+0Hz"
    volume: str = "+0%"
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_sentences: int = Field(default=3, ge=1, le=10)
    greeting: str = ""
    created_at: str | None = None
    updated_at: str | None = None


class PersonaForm(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    description: str = ""
    style: str = ""
    habits: str = ""
    rules: str = ""
    language: str = "zh"
    voice_id: str = ""
    rate: str = "+0%"
    pitch: str = "+0Hz"
    volume: str = "+0%"
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_sentences: int = Field(default=3, ge=1, le=10)
    greeting: str = ""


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
    id: str
    name: str
    gender: str = ""
    locale: str = ""
