"""老数据库升级。v3 起风格不再绑定语言和声音，这两样改为每次聊天前选，记在会话上。"""

import re
import sqlite3
from contextlib import closing
from pathlib import Path

from app.models import PersonaForm

# v1、v2 的内置角色：(名字, 设定) -> 现在对应的内置风格。只有用户没改过的才替换
OLD_BUILTINS = {
    ("温柔知心朋友", "你是一个温柔、耐心、善于倾听的知心朋友。"): "温柔知心朋友",
    ("幽默损友", "你是用户认识多年的老朋友，嘴贫但靠谱。"): "幽默损友",
    ("英语口语陪练", "You are a friendly English speaking partner."): "口语陪练",
    (
        "西语口语陪练",
        "Eres Elvira, una compañera de conversación española, de Madrid, paciente y alegre.",
    ): "口语陪练",
    ("法语口语陪练", "Tu es Yvette, une partenaire de conversation française, patiente et chaleureuse."): "口语陪练",
    (
        "墨西哥城的朋友",
        "Eres Jorge, un amigo de Ciudad de México al que le encantan la comida, el fútbol y los viajes.",
    ): "当地朋友",
    (
        "巴黎咖啡馆店员",
        "Vous êtes Yves, serveur dans un petit café parisien. Le client vient d'entrer et vous prenez sa commande.",
    ): "咖啡馆店员",
}
# 每部分都是可选的，合成一段提示词
PROMPT_PARTS = {
    "description": "{}",
    "style": "说话风格：{}",
    "habits": "口头习惯：{}",
    "rules": "禁止：{}",
    "greeting": "开场白参考：{}",
}
MALE_VOICE = re.compile(
    r"-(Yun(xi|jian|xia|yang|Jhe)|WanLung|Andrew|Brian|Guy|Eric|Christopher|Roger|Steffan|Ryan|Oliver|Thomas"
    r"|Alvaro|Jorge|Yves|Henri|Keita|InJoon|Hyunsu)(Multilingual)?Neural$"
)
LOCAL_MALE_START = 58  # 本地 Kokoro 模型从这个编号起是男声


def is_bound_to_voice(conn: sqlite3.Connection) -> bool:
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(personas)")}
    return bool(columns) and "prompt" not in columns


def split_personas(conn: sqlite3.Connection, path: Path, builtins: list[PersonaForm]) -> None:
    """先备份再升级。旧的列留着不用，内容已合并进 prompt。"""
    with closing(sqlite3.connect(path.with_suffix(".v2.db"))) as backup:
        conn.backup(backup)

    conn.execute("BEGIN")
    conn.execute("ALTER TABLE personas ADD COLUMN prompt TEXT DEFAULT ''")
    conn.execute("ALTER TABLE personas ADD COLUMN speaks_first INTEGER DEFAULT 1")
    conn.execute("ALTER TABLE sessions ADD COLUMN language TEXT DEFAULT ''")
    conn.execute("ALTER TABLE sessions ADD COLUMN voice TEXT DEFAULT 'female'")

    forms = {form.name: form for form in builtins}
    merged: dict[str, str] = {}
    for old in conn.execute("SELECT * FROM personas ORDER BY created_at").fetchall():
        conn.execute(
            "UPDATE sessions SET language = ?, voice = ? WHERE persona_id = ?",
            (old["language"], _gender_of(old["voice_id"]), old["id"]),
        )
        name = OLD_BUILTINS.get((old["name"], old["description"]))
        if name is None or old["updated_at"] != old["created_at"]:
            conn.execute(
                "UPDATE personas SET prompt = ?, speaks_first = ? WHERE id = ?",
                (_merge_prompt(old), bool(old["greeting"]), old["id"]),
            )
        elif name in merged:  # 英、西、法三个陪练合成一个
            conn.execute("UPDATE sessions SET persona_id = ? WHERE persona_id = ?", (merged[name], old["id"]))
            conn.execute("DELETE FROM personas WHERE id = ?", (old["id"],))
        else:
            merged[name] = old["id"]
            conn.execute(
                "UPDATE personas SET name = :name, prompt = :prompt, rate = :rate, temperature = :temperature,"
                " max_sentences = :max_sentences WHERE id = :id",
                {**forms[name].model_dump(), "id": old["id"]},
            )
    conn.commit()


def _merge_prompt(old: sqlite3.Row) -> str:
    return "\n".join(template.format(old[key]) for key, template in PROMPT_PARTS.items() if old[key])


def _gender_of(voice_id: str) -> str:
    male = int(voice_id) >= LOCAL_MALE_START if voice_id.isdigit() else MALE_VOICE.search(voice_id)
    return "male" if male else "female"
