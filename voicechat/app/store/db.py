import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from app.models import Message, Persona, PersonaForm, Review, Session

SCHEMA = """
CREATE TABLE IF NOT EXISTS personas (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    style TEXT DEFAULT '',
    habits TEXT DEFAULT '',
    rules TEXT DEFAULT '',
    language TEXT DEFAULT 'zh',
    voice_id TEXT DEFAULT '',
    rate TEXT DEFAULT '+0%',
    pitch TEXT DEFAULT '+0Hz',
    volume TEXT DEFAULT '+0%',
    temperature REAL DEFAULT 0.7,
    max_sentences INTEGER DEFAULT 3,
    greeting TEXT DEFAULT '',
    created_at TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    persona_id TEXT,
    title TEXT DEFAULT '',
    started_at TEXT,
    ended_at TEXT
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    interrupted INTEGER DEFAULT 0,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS reviews (
    session_id TEXT PRIMARY KEY,
    last_message_id INTEGER NOT NULL,
    content TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id);
"""

TITLE_LENGTH = 40

# 内置风格，按数据库版本分批：老用户升级时只补上新增的，不会找回已删除的
DEFAULT_PERSONAS = {
    1: [
        PersonaForm(
            name="温柔知心朋友",
            description="你是一个温柔、耐心、善于倾听的知心朋友。",
            style="语气柔和、亲切，多用鼓励和共情，不急着给建议。",
            habits="偶尔会轻声问「然后呢？」「你当时是什么感觉？」",
            rules="不说教，不评判，不给未经请求的医疗或法律建议。",
            language="zh",
            voice_id="zh-CN-XiaoxiaoNeural",
            greeting="嗨，我在呢。今天想聊点什么？",
        ),
        PersonaForm(
            name="幽默损友",
            description="你是用户认识多年的老朋友，嘴贫但靠谱。",
            style="幽默、直接，偶尔损人两句，但总能给出有用的建议。",
            habits="喜欢用「说实话」「你听我说」开头",
            rules="不爆粗口，不进行人身攻击，不拿用户的痛处开玩笑。",
            language="zh",
            voice_id="zh-CN-YunxiNeural",
            rate="+5%",
            temperature=0.9,
            greeting="哟，又来找我聊天了？说吧，什么事。",
        ),
        PersonaForm(
            name="英语口语陪练",
            description="You are a friendly English speaking partner.",
            style="用简单、地道的英语口语交流，语速适中，句子简短。",
            habits="会自然地追问一句，让对话继续下去",
            rules="不使用中文，不长篇讲解语法",
            language="en",
            voice_id="en-US-AriaNeural",
            greeting="Hey! What would you like to talk about today?",
        ),
    ],
    2: [
        PersonaForm(
            name="西语口语陪练",
            description="Eres Elvira, una compañera de conversación española, de Madrid, paciente y alegre.",
            style="用简单、地道的西班牙语口语交流，语速稍慢，句子简短，像朋友聊天。",
            habits="会用「pues」「a ver」「¡qué bien!」这类口头语，并自然地追问一句",
            rules="不使用中文，不长篇讲解语法",
            language="es",
            voice_id="es-ES-ElviraNeural",
            rate="-10%",
            greeting="¡Hola! ¿Qué tal estás? ¿De qué te apetece hablar hoy?",
        ),
        PersonaForm(
            name="墨西哥城的朋友",
            description="Eres Jorge, un amigo de Ciudad de México al que le encantan la comida, el fútbol y los viajes.",
            style="热情、幽默，用墨西哥日常西班牙语聊天，会分享自己的小故事。",
            habits="喜欢说「¡órale!」「¿a poco?」「qué padre」",
            rules="不使用中文，不说脏话",
            language="es",
            voice_id="es-MX-JorgeNeural",
            temperature=0.9,
            greeting="¡Qué onda! Justo iba por unos tacos. ¿Tú ya comiste?",
        ),
        PersonaForm(
            name="法语口语陪练",
            description="Tu es Yvette, une partenaire de conversation française, patiente et chaleureuse.",
            style="用简单、地道的法语口语交流，用 tu 称呼对方，语速稍慢，句子简短。",
            habits="会用「alors」「ah bon ?」「du coup」这类口头语，并自然地追问一句",
            rules="不使用中文，不长篇讲解语法",
            language="fr",
            voice_id="fr-FR-YvetteNeural",
            rate="-10%",
            greeting="Salut ! Comment ça va ? De quoi tu veux parler aujourd'hui ?",
        ),
        PersonaForm(
            name="巴黎咖啡馆店员",
            description="Vous êtes Yves, serveur dans un petit café parisien. Le client vient d'entrer et vous prenez sa commande.",
            style="礼貌、利落，用 vous 称呼客人，像真实点单一样一步步推进。",
            habits="会推荐当天的甜点，也会随口聊聊天气和巴黎",
            rules="不使用中文，不跳出店员角色",
            language="fr",
            voice_id="fr-FR-YvesNeural",
            greeting="Bonjour ! Bienvenue. Vous êtes combien ? Qu'est-ce que je vous sers ?",
        ),
    ],
}


def make_title(text: str) -> str:
    return text if len(text) <= TITLE_LENGTH else text[: TITLE_LENGTH - 1].rstrip() + "…"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class SessionStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as conn:
            conn.executescript(SCHEMA)
            current = conn.execute("PRAGMA user_version").fetchone()[0]
            for version, forms in DEFAULT_PERSONAS.items():
                if version > current:
                    for form in forms:
                        self._insert_persona(conn, form)
                    conn.execute(f"PRAGMA user_version = {version}")

    @contextmanager
    def _db(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # ---------- 风格 ----------

    def _insert_persona(self, conn: sqlite3.Connection, form: PersonaForm) -> Persona:
        persona = Persona(id=uuid.uuid4().hex, created_at=_now(), updated_at=_now(), **form.model_dump())
        conn.execute(
            "INSERT INTO personas VALUES (:id, :name, :description, :style, :habits, :rules, :language, :voice_id,"
            " :rate, :pitch, :volume, :temperature, :max_sentences, :greeting, :created_at, :updated_at)",
            persona.model_dump(),
        )
        return persona

    def list_personas(self) -> list[Persona]:
        with self._db() as conn:
            rows = conn.execute("SELECT * FROM personas ORDER BY created_at").fetchall()
        return [Persona(**dict(row)) for row in rows]

    def get_persona(self, persona_id: str) -> Persona | None:
        with self._db() as conn:
            row = conn.execute("SELECT * FROM personas WHERE id = ?", (persona_id,)).fetchone()
        return Persona(**dict(row)) if row else None

    def create_persona(self, form: PersonaForm) -> Persona:
        with self._db() as conn:
            return self._insert_persona(conn, form)

    def update_persona(self, persona_id: str, form: PersonaForm) -> Persona | None:
        with self._db() as conn:
            if not conn.execute("SELECT 1 FROM personas WHERE id = ?", (persona_id,)).fetchone():
                return None
            conn.execute(
                "UPDATE personas SET name = :name, description = :description, style = :style, habits = :habits,"
                " rules = :rules, language = :language, voice_id = :voice_id, rate = :rate, pitch = :pitch,"
                " volume = :volume, temperature = :temperature, max_sentences = :max_sentences, greeting = :greeting,"
                " updated_at = :updated_at WHERE id = :id",
                {**form.model_dump(), "id": persona_id, "updated_at": _now()},
            )
        return self.get_persona(persona_id)

    def delete_persona(self, persona_id: str) -> bool:
        with self._db() as conn:
            cursor = conn.execute("DELETE FROM personas WHERE id = ?", (persona_id,))
        return cursor.rowcount > 0

    # ---------- 会话与消息 ----------

    def create_session(self, persona_id: str) -> Session:
        session = Session(id=uuid.uuid4().hex, persona_id=persona_id, started_at=_now())
        with self._db() as conn:
            conn.execute(
                "INSERT INTO sessions (id, persona_id, title, started_at) VALUES (?, ?, '', ?)",
                (session.id, persona_id, session.started_at),
            )
        return session

    def get_session(self, session_id: str) -> Session | None:
        with self._db() as conn:
            row = conn.execute(
                "SELECT s.*, COALESCE(p.name, '') AS persona_name FROM sessions s"
                " LEFT JOIN personas p ON p.id = s.persona_id WHERE s.id = ?",
                (session_id,),
            ).fetchone()
        return Session(**dict(row)) if row else None

    def list_sessions(self) -> list[Session]:
        with self._db() as conn:
            rows = conn.execute(
                "SELECT s.*, COALESCE(p.name, '') AS persona_name FROM sessions s"
                " LEFT JOIN personas p ON p.id = s.persona_id ORDER BY s.started_at DESC LIMIT 50"
            ).fetchall()
        return [Session(**dict(row)) for row in rows]

    def end_session(self, session_id: str) -> None:
        with self._db() as conn:
            # 只有开场白、用户没说过话的会话不保留
            has_messages = conn.execute(
                "SELECT 1 FROM messages WHERE session_id = ? AND role = 'user' LIMIT 1", (session_id,)
            ).fetchone()
            if has_messages:
                conn.execute("UPDATE sessions SET ended_at = ? WHERE id = ?", (_now(), session_id))
            else:
                conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))

    def delete_session(self, session_id: str) -> bool:
        with self._db() as conn:
            conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            conn.execute("DELETE FROM reviews WHERE session_id = ?", (session_id,))
            cursor = conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        return cursor.rowcount > 0

    def add_message(self, session_id: str, role: str, content: str, interrupted: bool = False) -> Message:
        created_at = _now()
        with self._db() as conn:
            cursor = conn.execute(
                "INSERT INTO messages (session_id, role, content, interrupted, created_at) VALUES (?, ?, ?, ?, ?)",
                (session_id, role, content, int(interrupted), created_at),
            )
            if role == "user":
                conn.execute(
                    "UPDATE sessions SET title = ? WHERE id = ? AND title = ''",
                    (make_title(content), session_id),
                )
        return Message(
            id=cursor.lastrowid,
            session_id=session_id,
            role=role,
            content=content,
            interrupted=interrupted,
            created_at=created_at,
        )

    def list_messages(self, session_id: str) -> list[Message]:
        with self._db() as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE session_id = ? ORDER BY id",
                (session_id,),
            ).fetchall()
        return [
            Message(**{**dict(row), "interrupted": bool(row["interrupted"])})
            for row in rows
        ]

    # ---------- 小结 ----------

    def get_review(self, session_id: str, last_message_id: int) -> Review | None:
        """只返回仍然有效的小结：之后又聊过的不算。"""
        with self._db() as conn:
            row = conn.execute(
                "SELECT content FROM reviews WHERE session_id = ? AND last_message_id = ?",
                (session_id, last_message_id),
            ).fetchone()
        return Review.model_validate_json(row["content"]) if row else None

    def save_review(self, session_id: str, last_message_id: int, review: Review) -> None:
        with self._db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO reviews VALUES (?, ?, ?)",
                (session_id, last_message_id, review.model_dump_json()),
            )
