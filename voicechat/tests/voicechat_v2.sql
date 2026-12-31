-- 升级前（v2）的数据库，由当时的代码生成，用来测试升级
BEGIN TRANSACTION;
CREATE TABLE messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    interrupted INTEGER DEFAULT 0,
    created_at TEXT
);
CREATE TABLE personas (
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
INSERT INTO "personas" VALUES('p1','温柔知心朋友','你是我姐姐。','啰嗦','','','zh','zh-CN-XiaoxiaoNeural','+0%','+0Hz','+0%',0.7,3,'在吗','2026-12-01T10:00:00+00:00','2026-12-05T10:00:00+00:00');
INSERT INTO "personas" VALUES('p2','幽默损友','你是用户认识多年的老朋友，嘴贫但靠谱。','幽默、直接，偶尔损人两句，但总能给出有用的建议。','喜欢用「说实话」「你听我说」开头','不爆粗口，不进行人身攻击，不拿用户的痛处开玩笑。','zh','zh-CN-YunxiNeural','+5%','+0Hz','+0%',0.9,3,'哟，又来找我聊天了？说吧，什么事。','2026-12-01T10:00:00+00:00','2026-12-01T10:00:00+00:00');
INSERT INTO "personas" VALUES('p3','英语口语陪练','You are a friendly English speaking partner.','用简单、地道的英语口语交流，语速适中，句子简短。','会自然地追问一句，让对话继续下去','不使用中文，不长篇讲解语法','en','en-US-AriaNeural','+0%','+0Hz','+0%',0.7,3,'Hey! What would you like to talk about today?','2026-12-01T10:00:00+00:00','2026-12-01T10:00:00+00:00');
INSERT INTO "personas" VALUES('p4','西语口语陪练','Eres Elvira, una compañera de conversación española, de Madrid, paciente y alegre.','用简单、地道的西班牙语口语交流，语速稍慢，句子简短，像朋友聊天。','会用「pues」「a ver」「¡qué bien!」这类口头语，并自然地追问一句','不使用中文，不长篇讲解语法','es','es-ES-ElviraNeural','-10%','+0Hz','+0%',0.7,3,'¡Hola! ¿Qué tal estás? ¿De qué te apetece hablar hoy?','2026-12-01T10:00:00+00:00','2026-12-01T10:00:00+00:00');
INSERT INTO "personas" VALUES('p5','墨西哥城的朋友','Eres Jorge, un amigo de Ciudad de México al que le encantan la comida, el fútbol y los viajes.','热情、幽默，用墨西哥日常西班牙语聊天，会分享自己的小故事。','喜欢说「¡órale!」「¿a poco?」「qué padre」','不使用中文，不说脏话','es','es-MX-JorgeNeural','+0%','+0Hz','+0%',0.9,3,'¡Qué onda! Justo iba por unos tacos. ¿Tú ya comiste?','2026-12-01T10:00:00+00:00','2026-12-01T10:00:00+00:00');
INSERT INTO "personas" VALUES('p6','法语口语陪练','Tu es Yvette, une partenaire de conversation française, patiente et chaleureuse.','用简单、地道的法语口语交流，用 tu 称呼对方，语速稍慢，句子简短。','会用「alors」「ah bon ?」「du coup」这类口头语，并自然地追问一句','不使用中文，不长篇讲解语法','fr','fr-FR-YvetteNeural','-10%','+0Hz','+0%',0.7,3,'Salut ! Comment ça va ? De quoi tu veux parler aujourd''hui ?','2026-12-01T10:00:00+00:00','2026-12-01T10:00:00+00:00');
INSERT INTO "personas" VALUES('p7','巴黎咖啡馆店员','Vous êtes Yves, serveur dans un petit café parisien. Le client vient d''entrer et vous prenez sa commande.','礼貌、利落，用 vous 称呼客人，像真实点单一样一步步推进。','会推荐当天的甜点，也会随口聊聊天气和巴黎','不使用中文，不跳出店员角色','fr','fr-FR-YvesNeural','+0%','+0Hz','+0%',0.7,3,'Bonjour ! Bienvenue. Vous êtes combien ? Qu''est-ce que je vous sers ?','2026-12-01T10:00:00+00:00','2026-12-01T10:00:00+00:00');
INSERT INTO "personas" VALUES('p8','我的面试官','Un entrevistador','','','','es','60','+20%','+0Hz','+0%',0.7,3,'','2026-12-05T10:00:00+00:00','2026-12-05T10:00:00+00:00');
CREATE TABLE reviews (
    session_id TEXT PRIMARY KEY,
    last_message_id INTEGER NOT NULL,
    content TEXT NOT NULL
);
CREATE TABLE sessions (
    id TEXT PRIMARY KEY,
    persona_id TEXT,
    title TEXT DEFAULT '',
    started_at TEXT,
    ended_at TEXT
);
INSERT INTO "sessions" VALUES('s-gentle','p1','t','2026-12-06T10:00:00+00:00',NULL);
INSERT INTO "sessions" VALUES('s-funny','p2','t','2026-12-06T10:00:00+00:00',NULL);
INSERT INTO "sessions" VALUES('s-en','p3','t','2026-12-06T10:00:00+00:00',NULL);
INSERT INTO "sessions" VALUES('s-es','p4','t','2026-12-06T10:00:00+00:00',NULL);
INSERT INTO "sessions" VALUES('s-fr','p6','t','2026-12-06T10:00:00+00:00',NULL);
INSERT INTO "sessions" VALUES('s-jorge','p5','t','2026-12-06T10:00:00+00:00',NULL);
INSERT INTO "sessions" VALUES('s-cafe','p7','t','2026-12-06T10:00:00+00:00',NULL);
INSERT INTO "sessions" VALUES('s-mine','p8','t','2026-12-06T10:00:00+00:00',NULL);
INSERT INTO "sessions" VALUES('s-gone','deleted','t','2026-12-06T10:00:00+00:00',NULL);
CREATE INDEX idx_messages_session ON messages(session_id);
COMMIT;
PRAGMA user_version = 2;
