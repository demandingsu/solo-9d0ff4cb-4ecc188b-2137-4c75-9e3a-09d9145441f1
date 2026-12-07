"""SQLite 持久化：课文、词表（词 + 多组逐字读音）、人工指定。"""

from __future__ import annotations

import os
import sqlite3

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS texts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT NOT NULL,
    content    TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS words (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    text_id    INTEGER NOT NULL REFERENCES texts(id) ON DELETE CASCADE,
    word       TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE(text_id, word)
);

CREATE TABLE IF NOT EXISTS readings (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    word_id       INTEGER NOT NULL REFERENCES words(id) ON DELETE CASCADE,
    pinyin_json   TEXT NOT NULL,          -- ["hàn","zì"]，长度必须等于词的汉字数
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- 人工指定：锚点用「全文汉字序号区间」+ 片段快照；
-- 删除词/读音时外键置空，但快照与锚点保留，从而在原处保留选择。
CREATE TABLE IF NOT EXISTS manual_selections (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    text_id          INTEGER NOT NULL REFERENCES texts(id) ON DELETE CASCADE,
    han_start        INTEGER NOT NULL,    -- 全局汉字序号（含）
    han_end          INTEGER NOT NULL,    -- 全局汉字序号（不含）
    span_text        TEXT NOT NULL,       -- 锚点片段文字快照
    word_id          INTEGER REFERENCES words(id) ON DELETE SET NULL,
    reading_id       INTEGER REFERENCES readings(id) ON DELETE SET NULL,
    word_snapshot    TEXT,                -- 当时选用的词面
    reading_snapshot TEXT,                -- 当时选用读音的 JSON 数组；仅指定用词时为 NULL
    created_at       TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at       TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_words_text ON words(text_id);
CREATE INDEX IF NOT EXISTS idx_readings_word ON readings(word_id);
CREATE INDEX IF NOT EXISTS idx_sel_text ON manual_selections(text_id);

-- 预习推荐：本班「已经会读」的（字, 音）清单。
-- 老师手填与勾选实际教过的推荐项都按清单上显示的字和音原样入库；
-- (hanzi, pinyin) 唯一，同字异音是不同行，重复勾选只更新时间戳。
CREATE TABLE IF NOT EXISTS known_pronunciations (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    hanzi      TEXT NOT NULL,
    pinyin     TEXT NOT NULL,
    source     TEXT NOT NULL DEFAULT 'manual',  -- manual=手填；recommend=勾选推荐项
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE(hanzi, pinyin)
);

-- 预习工作台最近一次配置（单老师工具，单行 id=1）：
-- 记住所选课文与每篇上限，使「勾选已教 -> 入库 -> 按当前读音重算」的 PRG 闭环
-- 在刷新/跳转后仍用同一批选择。
CREATE TABLE IF NOT EXISTS prep_state (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    text_ids_json TEXT NOT NULL DEFAULT '[]',
    caps_json     TEXT NOT NULL DEFAULT '{}',
    updated_at    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_known_pairs ON known_pronunciations(hanzi, pinyin);
"""


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        path = current_app.config["DATABASE_PATH"]
        parent = os.path.dirname(os.path.abspath(path))
        os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        g.db = conn
    return g.db


def close_db(_exc=None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db() -> None:
    db = get_db()
    db.executescript(SCHEMA)
    db.commit()


def init_app(app) -> None:
    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db()
