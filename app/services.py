"""数据装载与分析编排：把 SQLite 行组装成引擎需要的结构。"""

from __future__ import annotations

import json
from typing import Any

from .engine import analyze, build_tokens, han_units


def load_lesson(db, text_id: int) -> dict[str, Any] | None:
    text_row = db.execute("SELECT * FROM texts WHERE id = ?", (text_id,)).fetchone()
    if text_row is None:
        return None

    word_rows = db.execute(
        "SELECT * FROM words WHERE text_id = ? ORDER BY id", (text_id,)
    ).fetchall()

    words: list[dict[str, Any]] = []
    for w in word_rows:
        reading_rows = db.execute(
            "SELECT * FROM readings WHERE word_id = ? ORDER BY id", (w["id"],)
        ).fetchall()
        readings = [
            {"id": r["id"], "pinyin": json.loads(r["pinyin_json"])} for r in reading_rows
        ]
        words.append({"id": w["id"], "text": w["word"], "readings": readings})

    sel_rows = db.execute(
        "SELECT * FROM manual_selections WHERE text_id = ? ORDER BY han_start, id",
        (text_id,),
    ).fetchall()

    selections: list[dict[str, Any]] = []
    for s in sel_rows:
        word = next((w for w in words if w["id"] == s["word_id"]), None)
        reading = None
        if s["reading_id"] is not None and word is not None:
            reading = next((r for r in word["readings"] if r["id"] == s["reading_id"]), None)
        selection = dict(s)
        selection["reading_snapshot"] = (
            json.loads(s["reading_snapshot"]) if s["reading_snapshot"] else None
        )
        selection["word"] = word
        selection["reading"] = reading
        selections.append(selection)

    return {"text": dict(text_row), "words": words, "selections": selections}


def analyze_lesson(lesson: dict[str, Any]) -> dict[str, Any]:
    return analyze(lesson["text"]["content"], lesson["words"], lesson["selections"])


def lesson_tokens(lesson: dict[str, Any], analysis: dict[str, Any]) -> list[dict[str, Any]]:
    return build_tokens(lesson["text"]["content"], analysis)


def selection_marks(analysis: dict[str, Any]) -> dict[int, list[dict[str, Any]]]:
    """每个全局汉字序号上的人工指定标记（含失效选择）。"""
    marks: dict[int, list[dict[str, Any]]] = {}
    for s in analysis["selections"]:
        for hi in range(int(s["han_start"]), int(s["han_end"])):
            marks.setdefault(hi, []).append(
                {
                    "id": s["id"],
                    "issue_kind": s.get("issue_kind"),
                    "fragment": s.get("span_text"),
                }
            )
    return marks


def present_lesson_tokens(tokens: list[dict[str, Any]], marks: dict[int, list[dict[str, Any]]]):
    """给工作台 token 补充展示用类名与拼音文本（模板保持极简，避免模板空白进入 pre-wrap 流）。"""
    for t in tokens:
        if t.get("kind") != "han":
            continue
        info = t.get("info") or {}
        mark_list = marks.get(t["hi"], [])
        stale = any(m.get("issue_kind") for m in mark_list)
        classes = ["han-cell"]
        if info.get("disagree"):
            classes.append("is-conflict")
        if info.get("missing"):
            classes.append("is-gap")
        if info.get("pinyin") and not info.get("disagree") and not info.get("missing"):
            classes.append("is-ok")
        if mark_list:
            classes.append("is-anchored")
        if stale:
            classes.append("is-stale")
        t["cell_class"] = " ".join(classes)
        if info.get("pinyin"):
            t["py_text"] = info["pinyin"]
        elif info.get("candidates"):
            t["py_text"] = " / ".join(info["candidates"])
        else:
            t["py_text"] = "？"
        tip_parts = [f"汉字「{t['ch']}」（全局字位 {t['hi'] + 1}）"]
        if info.get("candidates"):
            tip_parts.append("可能读音：" + "、".join(info["candidates"]))
        t["title"] = "；".join(tip_parts)
    return tokens


def lesson_bootstrap_json(lesson: dict[str, Any]) -> dict[str, Any]:
    """给前端模态框用的精简词表/选择数据。"""
    return {
        "words": [
            {
                "id": w["id"],
                "text": w["text"],
                "readings": [{"id": r["id"], "pinyin": r["pinyin"]} for r in w["readings"]],
            }
            for w in lesson["words"]
        ],
        "selections": [
            {
                "id": s["id"],
                "han_start": s["han_start"],
                "han_end": s["han_end"],
                "span_text": s["span_text"],
                "word_id": s["word_id"],
                "reading_id": s["reading_id"],
                "issue_kind": s.get("issue_kind"),
            }
            for s in lesson["selections"]
        ],
    }


EXAMPLE_TITLE = "示例课：明天我们学习汉字"
EXAMPLE_CONTENT = "明天我们学习汉字。"

EXAMPLE_WORDS = [
    ("明天", [["míng", "tiān"]]),
    ("我们", [["wǒ", "men"]]),
    ("学习", [["xué", "xí"]]),
    ("汉字", [["hàn", "zì"]]),
    ("明", [["míng"]]),
    ("天", [["tiān"]]),
    ("我", [["wǒ"]]),
    ("们", [["men"]]),
    ("学", [["xué"]]),
    ("习", [["xí"]]),
    ("汉", [["hàn"]]),
    ("字", [["zì"]]),
]


def seed_example(db) -> int:
    """创建一节内置示例课：同一批字存在多种切词，但逐字拼音完全一致。"""
    cur = db.execute(
        "INSERT INTO texts (title, content) VALUES (?, ?)",
        (EXAMPLE_TITLE, EXAMPLE_CONTENT),
    )
    text_id = cur.lastrowid
    word_ids: dict[str, int] = {}
    for word, groups in EXAMPLE_WORDS:
        wc = db.execute(
            "INSERT INTO words (text_id, word) VALUES (?, ?)", (text_id, word)
        )
        wid = wc.lastrowid
        word_ids[word] = wid
        for py in groups:
            db.execute(
                "INSERT INTO readings (word_id, pinyin_json) VALUES (?, ?)",
                (wid, json.dumps(py, ensure_ascii=False)),
            )
    # 一条示范人工指定：固定「学习」的用词与读音
    units = han_units(EXAMPLE_CONTENT)
    span = "学习"
    hs = next(u["hi"] for u in units if u["ch"] == "学")
    he = hs + len(span)
    xuexi_wid = word_ids["学习"]
    rid = db.execute(
        "SELECT id FROM readings WHERE word_id=? ORDER BY id LIMIT 1", (xuexi_wid,)
    ).fetchone()["id"]
    db.execute(
        """INSERT INTO manual_selections
           (text_id, han_start, han_end, span_text, word_id, reading_id,
            word_snapshot, reading_snapshot)
           VALUES (?,?,?,?,?,?,?,?)""",
        (
            text_id,
            hs,
            he,
            span,
            xuexi_wid,
            rid,
            span,
            json.dumps(["xué", "xí"], ensure_ascii=False),
        ),
    )
    db.commit()
    return text_id


# ---------------------------------------------------------------- 预习推荐演示方案

# 四篇自读课文：刻意安排跨篇共用字音（天/来/了、读/书）与足够的篇内独有字，
# 每篇只用单字词 + 唯一读音，保证开箱即「校定完成、可推荐」。
PREP_DEMO_LESSONS: list[dict[str, Any]] = [
    {
        "title": "自读一：秋天",
        "content": "秋天来了，树叶黄了。",
        "chars": [
            ("秋", "qiū"), ("天", "tiān"), ("来", "lái"), ("了", "le"),
            ("树", "shù"), ("叶", "yè"), ("黄", "huáng"),
        ],
        "cap": 1,
        "known": [("秋", "qiū"), ("树", "shù"), ("叶", "yè"), ("黄", "huáng")],
    },
    {
        "title": "自读二：春天",
        "content": "春天来了，花儿开了。",
        "chars": [
            ("春", "chūn"), ("天", "tiān"), ("来", "lái"), ("了", "le"),
            ("花", "huā"), ("儿", "ér"), ("开", "kāi"),
        ],
        "cap": 1,
        "known": [("春", "chūn"), ("花", "huā"), ("儿", "ér"), ("开", "kāi")],
    },
    {
        "title": "自读三：读书",
        "content": "我读书，我写字。",
        "chars": [("我", "wǒ"), ("读", "dú"), ("书", "shū"), ("写", "xiě"), ("字", "zì")],
        "cap": 1,
        "known": [("我", "wǒ"), ("写", "xiě"), ("字", "zì")],
    },
    {
        "title": "自读四：天地人",
        "content": "天大，人要读书。",
        "chars": [("天", "tiān"), ("大", "dà"), ("人", "rén"), ("要", "yào"),
                  ("读", "dú"), ("书", "shū")],
        "cap": 2,
        "known": [],
    },
]


def seed_prep_demo(db) -> dict[str, Any]:
    """创建一套可直接演示预习推荐闭环的 4 篇课文，并写好已会清单与工作台配置。

    返回 {"text_ids": [...], "caps": {id: cap}, "known_added": n}。
    重复点击会新建一组课文（与「载入示例课」一致），配置指向最新一组。
    """
    import json as _json

    text_ids: list[int] = []
    caps: dict[int, int] = {}
    known_pairs: list[tuple[str, str]] = []
    for spec in PREP_DEMO_LESSONS:
        cur = db.execute(
            "INSERT INTO texts (title, content) VALUES (?, ?)",
            (spec["title"], spec["content"]),
        )
        text_id = cur.lastrowid
        text_ids.append(text_id)
        caps[text_id] = int(spec["cap"])
        for ch, py in spec["chars"]:
            wc = db.execute(
                "INSERT INTO words (text_id, word) VALUES (?, ?)", (text_id, ch)
            )
            db.execute(
                "INSERT INTO readings (word_id, pinyin_json) VALUES (?, ?)",
                (wc.lastrowid, _json.dumps([py], ensure_ascii=False)),
            )
        for pair in spec["known"]:
            known_pairs.append(pair)

    for ch, py in known_pairs:
        db.execute(
            """INSERT INTO known_pronunciations (hanzi, pinyin, source)
               VALUES (?, ?, 'manual')
               ON CONFLICT(hanzi, pinyin) DO UPDATE
                 SET updated_at=datetime('now','localtime')""",
            (ch, py),
        )

    db.execute(
        """INSERT INTO prep_state (id, text_ids_json, caps_json)
           VALUES (1, ?, ?)
           ON CONFLICT(id) DO UPDATE SET
             text_ids_json=excluded.text_ids_json,
             caps_json=excluded.caps_json,
             updated_at=datetime('now','localtime')""",
        (_json.dumps(text_ids), _json.dumps({str(k): v for k, v in caps.items()})),
    )
    db.commit()
    return {"text_ids": text_ids, "caps": caps, "known_added": len(known_pairs)}
