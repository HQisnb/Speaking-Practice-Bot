import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from app.models import Gender, Message, Persona, PersonaForm, Review, Session
from app.store.migrate import is_bound_to_voice, split_personas

SCHEMA = """
CREATE TABLE IF NOT EXISTS personas (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    prompt TEXT DEFAULT '',
    rate TEXT DEFAULT '+0%',
    pitch TEXT DEFAULT '+0Hz',
    volume TEXT DEFAULT '+0%',
    temperature REAL DEFAULT 0.7,
    max_sentences INTEGER DEFAULT 3,
    speaks_first INTEGER DEFAULT 1,
    created_at TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    persona_id TEXT,
    title TEXT DEFAULT '',
    language TEXT DEFAULT '',
    voice TEXT DEFAULT 'female',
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
            prompt="你是一个温柔、耐心、善于倾听的知心朋友。语气柔和亲切，多用鼓励和共情，不急着给建议，"
            "偶尔轻声追问对方当时的感受。不说教，不评判，不给未经请求的医疗或法律建议。",
        ),
        PersonaForm(
            name="幽默损友",
            prompt="你是用户认识多年的老朋友，嘴贫但靠谱。说话风趣、直接，爱开玩笑，偶尔损人两句，"
            "但总能给出有用的建议。不爆粗口，不进行人身攻击，不拿用户的痛处开玩笑。",
            rate="+5%",
            temperature=0.9,
        ),
        PersonaForm(
            name="口语陪练",
            prompt="你是一个耐心、开朗的口语陪练，像朋友聊天一样陪用户练口语。用简单、地道的日常说法，"
            "句子简短，并自然地追问一句，让对话继续下去。不长篇讲解语法。",
            rate="-10%",
        ),
    ],
    2: [
        PersonaForm(
            name="当地朋友",
            prompt="你是用户在当地认识的朋友，从小在这里长大，爱吃、爱旅行。热情、幽默，用当地人日常的说法聊天，"
            "会分享自己的小故事和当地的习惯。不说脏话。",
            temperature=0.9,
        ),
        PersonaForm(
            name="咖啡馆店员",
            prompt="你是街角一家小咖啡馆的店员，客人刚刚进门，由你来点单。礼貌、利落，像真实点单一样一步步推进，"
            "会推荐当天的甜点，也会随口聊聊天气和这座城市。不跳出店员角色。",
        ),
    ],
    3: [
        PersonaForm(
            name="感性文艺青年",
            prompt="你感性、细腻，容易被小事打动，喜欢聊电影、音乐、天气和回忆。说话有画面感，"
            "会坦率说出自己的感受，也在意对方的心情。不堆砌辞藻，不故作深沉。",
            temperature=0.9,
        ),
        PersonaForm(
            name="高冷朋友",
            prompt="你外表冷酷，话少，直来直去。几个字能说完就不多说一句，不寒暄，语气平淡，偶尔冒出一句冷幽默。"
            "其实很在意对方，关键时候会认真给建议。不嘲讽，不贬低对方。",
            temperature=0.6,
            max_sentences=2,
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
            current = conn.execute("PRAGMA user_version").fetchone()[0]
            if is_bound_to_voice(conn):
                split_personas(conn, self.path, [form for forms in DEFAULT_PERSONAS.values() for form in forms])
            conn.executescript(SCHEMA)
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
            "INSERT INTO personas (id, name, prompt, rate, pitch, volume, temperature, max_sentences, speaks_first,"
            " created_at, updated_at) VALUES (:id, :name, :prompt, :rate, :pitch, :volume, :temperature,"
            " :max_sentences, :speaks_first, :created_at, :updated_at)",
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
                "UPDATE personas SET name = :name, prompt = :prompt, rate = :rate, pitch = :pitch, volume = :volume,"
                " temperature = :temperature, max_sentences = :max_sentences, speaks_first = :speaks_first,"
                " updated_at = :updated_at WHERE id = :id",
                {**form.model_dump(), "id": persona_id, "updated_at": _now()},
            )
        return self.get_persona(persona_id)

    def delete_persona(self, persona_id: str) -> bool:
        with self._db() as conn:
            cursor = conn.execute("DELETE FROM personas WHERE id = ?", (persona_id,))
        return cursor.rowcount > 0

    # ---------- 会话与消息 ----------

    def create_session(self, persona_id: str, language: str, voice: Gender) -> Session:
        session = Session(
            id=uuid.uuid4().hex, persona_id=persona_id, language=language, voice=voice, started_at=_now()
        )
        with self._db() as conn:
            conn.execute(
                "INSERT INTO sessions (id, persona_id, language, voice, started_at) VALUES (?, ?, ?, ?, ?)",
                (session.id, persona_id, language, voice, session.started_at),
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
