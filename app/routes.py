"""Web 路由：课文列表、课文工作台、词表/读音/人工指定的增删、打印页与 JSON 分析。"""

from __future__ import annotations

import json
import re
from datetime import datetime

from flask import (
    Blueprint,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from . import db as db_module
from .engine import (
    is_han_char,
    normalize_syllables,
    build_runs,
    han_units,
)
from .services import (
    analyze_lesson,
    lesson_bootstrap_json,
    lesson_tokens,
    load_lesson,
    present_lesson_tokens,
    seed_example,
    selection_marks,
)

bp = Blueprint("main", __name__)


class MutationError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def wants_json() -> bool:
    return (
        request.is_json
        or request.args.get("format") == "json"
        or "application/json" in request.headers.get("Accept", "")
    )


def request_data() -> dict:
    """统一读取 JSON 或表单；表单里的 readings_json 隐藏域会被解析。"""
    if request.is_json:
        return request.get_json(silent=True) or {}
    data = {k: v for k, v in request.form.items()}
    if data.get("readings_json"):
        try:
            data["readings"] = json.loads(data["readings_json"])
        except json.JSONDecodeError as exc:
            raise MutationError("读音组数据格式有误，请重新填写") from exc
    return data


def mutation_done(text_id: int, extra: dict | None = None):
    if wants_json():
        payload = {"ok": True}
        if extra:
            payload.update(extra)
        return jsonify(payload)
    return redirect(url_for("main.lesson_page", text_id=text_id))


@bp.errorhandler(MutationError)
def handle_mutation_error(err: MutationError):
    if wants_json():
        return jsonify({"ok": False, "error": str(err)}), err.status
    flash(str(err), "error")
    return redirect(request.referrer or url_for("main.index"))


@bp.get("/healthz")
def healthz():
    return jsonify({"ok": True, "service": "pinyin-class"})


# ---------------------------------------------------------------- 课文列表

@bp.get("/")
def index():
    db = db_module.get_db()
    rows = db.execute("SELECT * FROM texts ORDER BY updated_at DESC, id DESC").fetchall()
    lessons = []
    for row in rows:
        lesson = load_lesson(db, row["id"])
        analysis = analyze_lesson(lesson)
        lessons.append(
            {
                "id": row["id"],
                "title": row["title"],
                "updated_at": row["updated_at"],
                "han_count": analysis["han_count"],
                "run_count": analysis["run_count"],
                "printable": analysis["printable"],
                "blocker_count": len(analysis["blockers"]),
                "word_count": len(lesson["words"]),
                "selection_count": len(lesson["selections"]),
            }
        )
    return render_template("index.html", lessons=lessons)


@bp.post("/texts/create")
def create_text():
    data = request_data()
    title = (data.get("title") or "").strip()
    content = data.get("content") or ""
    if not content.strip():
        raise MutationError("请录入课文内容（至少一个字）")
    if not title:
        title = f"课文 {datetime.now().strftime('%m-%d %H:%M')}"
    db = db_module.get_db()
    cur = db.execute("INSERT INTO texts (title, content) VALUES (?, ?)", (title, content))
    db.commit()
    text_id = cur.lastrowid
    if wants_json():
        return jsonify({"ok": True, "id": text_id, "url": url_for("main.lesson_page", text_id=text_id)})
    return redirect(url_for("main.lesson_page", text_id=text_id))


@bp.post("/texts/example")
def create_example():
    db = db_module.get_db()
    text_id = seed_example(db)
    if wants_json():
        return jsonify({"ok": True, "id": text_id, "url": url_for("main.lesson_page", text_id=text_id)})
    flash("已创建一节可直接打印的示例课：多种切词但逐字拼音一致，可在课文中试试指定读音。", "success")
    return redirect(url_for("main.lesson_page", text_id=text_id))


# ---------------------------------------------------------------- 课文工作台

def _render_lesson(text_id: int):
    db = db_module.get_db()
    lesson = load_lesson(db, text_id)
    if lesson is None:
        from flask import abort

        abort(404)
    analysis = analyze_lesson(lesson)
    tokens = present_lesson_tokens(lesson_tokens(lesson, analysis), selection_marks(analysis))
    marks = selection_marks(analysis)
    bootstrap = lesson_bootstrap_json(lesson)
    return render_template(
        "lesson.html",
        lesson=lesson,
        text=lesson["text"],
        words=lesson["words"],
        selections=analysis["selections"],
        analysis=analysis,
        tokens=tokens,
        marks=marks,
        bootstrap=bootstrap,
    )


@bp.get("/texts/<int:text_id>")
def lesson_page(text_id: int):
    return _render_lesson(text_id)


@bp.post("/texts/<int:text_id>/update")
def update_text(text_id: int):
    db = db_module.get_db()
    row = db.execute("SELECT id FROM texts WHERE id=?").fetchone()
    if row is None:
        raise MutationError("课文不存在", 404)
    data = request_data()
    title = (data.get("title") or "").strip() or f"课文 {datetime.now().strftime('%m-%d %H:%M')}"
    content = data.get("content") or ""
    if not content.strip():
        raise MutationError("课文内容不能为空")
    db.execute(
        "UPDATE texts SET title=?, content=?, updated_at=datetime('now','localtime') WHERE id=?",
        (title, content, text_id),
    )
    db.commit()
    flash("课文已保存，分析结果已重新计算。", "success")
    return mutation_done(text_id)


@bp.get("/api/texts/<int:text_id>/analysis")
def analysis_json(text_id: int):
    db = db_module.get_db()
    lesson = load_lesson(db, text_id)
    if lesson is None:
        return jsonify({"ok": False, "error": "课文不存在"}), 404
    return jsonify({"ok": True, "analysis": analyze_lesson(lesson)})


# ---------------------------------------------------------------- 词表与读音

def _parse_word_input(data: dict) -> tuple[str, list[list[str]]]:
    word = (data.get("word") or "").strip()
    if not word:
        raise MutationError("请填写词语")
    if not all(is_han_char(c) for c in word):
        raise MutationError("词语只能由汉字组成（标点、字母、数字请放在课文里，不进词表）")
    if len(word) > 12:
        raise MutationError("单个词语最多 12 个汉字")

    groups = data.get("readings")
    if groups is None:
        raw_lines = data.get("readings_text") or ""
        groups = [
            re.split(r"[\s,，、；;]+", line.strip())
            for line in raw_lines.splitlines()
            if line.strip()
        ]
    if not isinstance(groups, list) or len(groups) == 0:
        raise MutationError("请至少填写一组逐字读音（每个汉字对应一个音节）")

    parsed: list[list[str]] = []
    for idx, group in enumerate(groups, start=1):
        if isinstance(group, str):
            group = re.split(r"[\s,，、]+", group.strip())
        try:
            syllables = normalize_syllables(group)
        except ValueError as exc:
            raise MutationError(f"第 {idx} 组读音有误：{exc}") from exc
        if len(syllables) != len(word):
            raise MutationError(
                f"词语「{word}」有 {len(word)} 个字，但第 {idx} 组读音只填了 "
                f"{len(syllables)} 个音节，必须逐字对应"
            )
        parsed.append(syllables)
    return word, parsed


@bp.post("/texts/<int:text_id>/words")
def add_word(text_id: int):
    db = db_module.get_db()
    if db.execute("SELECT id FROM texts WHERE id=?", (text_id,)).fetchone() is None:
        raise MutationError("课文不存在", 404)
    data = request_data()
    word, groups = _parse_word_input(data)
    exists = db.execute(
        "SELECT id FROM words WHERE text_id=? AND word=?", (text_id, word)
    ).fetchone()
    if exists is not None:
        raise MutationError(f"词表中已经有「{word}」，可以在它下面继续添加读音组")
    cur = db.execute("INSERT INTO words (text_id, word) VALUES (?, ?)", (text_id, word))
    word_id = cur.lastrowid
    reading_ids = []
    for py in groups:
        rc = db.execute(
            "INSERT INTO readings (word_id, pinyin_json) VALUES (?, ?)",
            (word_id, json.dumps(py, ensure_ascii=False)),
        )
        reading_ids.append(rc.lastrowid)
    db.commit()
    flash(f"已添加词「{word}」和 {len(groups)} 组逐字读音。", "success")
    return mutation_done(text_id, {"word_id": word_id, "reading_ids": reading_ids})


@bp.post("/words/<int:word_id>/readings")
def add_reading(word_id: int):
    db = db_module.get_db()
    w = db.execute("SELECT * FROM words WHERE id=?", (word_id,)).fetchone()
    if w is None:
        raise MutationError("词不存在", 404)
    data = request_data()
    pinyin = data.get("pinyin")
    if pinyin is None:
        raw = (data.get("pinyin_text") or "").strip()
        pinyin = re.split(r"[\s,，、]+", raw) if raw else []
    try:
        syllables = normalize_syllables(pinyin)
    except ValueError as exc:
        raise MutationError(str(exc)) from exc
    if len(syllables) != len(w["word"]):
        raise MutationError(
            f"「{w['word']}」有 {len(w['word'])} 个字，新读音组必须填 {len(w['word'])} 个音节"
        )
    cur = db.execute(
        "INSERT INTO readings (word_id, pinyin_json) VALUES (?, ?)",
        (word_id, json.dumps(syllables, ensure_ascii=False)),
    )
    db.commit()
    flash(f"已为「{w['word']}」添加一组读音：{' '.join(syllables)}。", "success")
    return mutation_done(w["text_id"], {"reading_id": cur.lastrowid})


@bp.post("/readings/<int:reading_id>/delete")
def delete_reading(reading_id: int):
    db = db_module.get_db()
    row = db.execute(
        "SELECT r.id, w.text_id, w.word FROM readings r JOIN words w ON w.id=r.word_id "
        "WHERE r.id=?",
        (reading_id,),
    ).fetchone()
    if row is None:
        raise MutationError("读音组不存在", 404)
    # 外键 ON DELETE SET NULL 会把人工指定的 reading_id 置空；快照保留。
    db.execute("DELETE FROM readings WHERE id=?", (reading_id,))
    db.commit()
    flash(f"已删除「{row['word']}」的一组读音；若该读音曾被人工指定，原选择会保留并提示重选。", "warning")
    return mutation_done(row["text_id"])


@bp.post("/words/<int:word_id>/delete")
def delete_word(word_id: int):
    db = db_module.get_db()
    row = db.execute("SELECT id, text_id, word FROM words WHERE id=?", (word_id,)).fetchone()
    if row is None:
        raise MutationError("词不存在", 404)
    # 读音随词级联删除；人工指定的 word_id/reading_id 由外键置空，快照与锚点保留。
    db.execute("DELETE FROM words WHERE id=?", (word_id,))
    db.commit()
    flash(f"已从词表删除「{row['word']}」；引用它的人工指定仍保留在原处，请重选或取消。", "warning")
    return mutation_done(row["text_id"])


# ---------------------------------------------------------------- 人工指定

def _validate_selection(db, text_id: int, data: dict, exclude_id: int | None = None):
    text_row = db.execute("SELECT content FROM texts WHERE id=?", (text_id,)).fetchone()
    if text_row is None:
        raise MutationError("课文不存在", 404)
    content = text_row["content"]
    units = han_units(content)
    runs = build_runs(content, units)

    try:
        hs = int(data.get("han_start"))
        he = int(data.get("han_end"))
    except (TypeError, ValueError) as exc:
        raise MutationError("请在课文中选择一个字位片段") from exc
    if not (0 <= hs < he <= len(units)):
        raise MutationError("选择的字位范围无效")

    run = next((r for r in runs if r["start_hi"] <= hs and he <= r["end_hi"]), None)
    if run is None:
        raise MutationError("指定片段必须位于同一段连续汉字内，不能跨过标点或换行")

    span = "".join(u["ch"] for u in units[hs:he])

    try:
        word_id = int(data.get("word_id") or 0)
    except (TypeError, ValueError) as exc:
        raise MutationError("请选择词表中的用词") from exc
    word = db.execute(
        "SELECT * FROM words WHERE id=? AND text_id=?", (word_id, text_id)
    ).fetchone()
    if word is None:
        raise MutationError("请选择词表中属于本课的用词")
    if word["word"] != span:
        raise MutationError(f"所选词「{word['word']}」与片段「{span}」的文字不一致")

    reading_raw = data.get("reading_id")
    reading_id = None
    if reading_raw not in (None, "", 0, "0"):
        try:
            reading_id = int(reading_raw)
        except (TypeError, ValueError) as exc:
            raise MutationError("读音选择无效") from exc
        reading = db.execute(
            "SELECT * FROM readings WHERE id=? AND word_id=?", (reading_id, word_id)
        ).fetchone()
        if reading is None:
            raise MutationError("请选择该词下有效的读音组")
        if len(json.loads(reading["pinyin_json"])) != len(span):
            raise MutationError("读音组字数与指定片段不一致")
    else:
        reading = None

    overlap_rows = db.execute(
        "SELECT id, han_start, han_end FROM manual_selections WHERE text_id=?",
        (text_id,),
    ).fetchall()
    for other in overlap_rows:
        if exclude_id is not None and other["id"] == exclude_id:
            continue
        if hs < other["han_end"] and other["han_start"] < he:
            raise MutationError("选择的片段与已有人工指定重叠，请先取消或修改那条指定")

    return span, word, reading


@bp.post("/texts/<int:text_id>/selections")
def create_selection(text_id: int):
    db = db_module.get_db()
    data = request_data()
    span, word, reading = _validate_selection(db, text_id, data)
    db.execute(
        """INSERT INTO manual_selections
           (text_id, han_start, han_end, span_text, word_id, reading_id,
            word_snapshot, reading_snapshot)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            text_id,
            int(data["han_start"]),
            int(data["han_end"]),
            span,
            word["id"],
            reading["id"] if reading else None,
            word["word"],
            json.dumps(json.loads(reading["pinyin_json"]), ensure_ascii=False) if reading else None,
        ),
    )
    db.commit()
    flash(f"已在「{span}」处指定用词「{word['word']}」"
          + (f"与读音 {' '.join(json.loads(reading['pinyin_json']))}。" if reading else "（未固定读音）。"),
          "success")
    return mutation_done(text_id)


@bp.post("/selections/<int:selection_id>/update")
def update_selection(selection_id: int):
    db = db_module.get_db()
    sel = db.execute("SELECT * FROM manual_selections WHERE id=?", (selection_id,)).fetchone()
    if sel is None:
        raise MutationError("人工指定不存在", 404)
    text_id = sel["text_id"]
    data = request_data()
    # 重选默认沿用原锚点；前端也可提交新的字位范围
    data.setdefault("han_start", sel["han_start"])
    data.setdefault("han_end", sel["han_end"])
    span, word, reading = _validate_selection(db, text_id, data, exclude_id=selection_id)
    db.execute(
        """UPDATE manual_selections
           SET han_start=?, han_end=?, span_text=?, word_id=?, reading_id=?,
               word_snapshot=?, reading_snapshot=?, updated_at=datetime('now','localtime')
           WHERE id=?""",
        (
            int(data["han_start"]),
            int(data["han_end"]),
            span,
            word["id"],
            reading["id"] if reading else None,
            word["word"],
            json.dumps(json.loads(reading["pinyin_json"]), ensure_ascii=False) if reading else None,
            selection_id,
        ),
    )
    db.commit()
    flash("已按新的用词/读音更新指定，分析结果已重新计算。", "success")
    return mutation_done(text_id)


@bp.post("/selections/<int:selection_id>/delete")
def delete_selection(selection_id: int):
    db = db_module.get_db()
    sel = db.execute("SELECT text_id FROM manual_selections WHERE id=?", (selection_id,)).fetchone()
    if sel is None:
        raise MutationError("人工指定不存在", 404)
    db.execute("DELETE FROM manual_selections WHERE id=?", (selection_id,))
    db.commit()
    flash("已取消该处的人工指定，恢复按词表自动求所有完整读法。", "success")
    return mutation_done(sel["text_id"])


# ---------------------------------------------------------------- 打印

@bp.get("/texts/<int:text_id>/print")
def print_page(text_id: int):
    db = db_module.get_db()
    lesson = load_lesson(db, text_id)
    if lesson is None:
        from flask import abort

        abort(404)
    analysis = analyze_lesson(lesson)
    tokens = lesson_tokens(lesson, analysis)
    return render_template(
        "print.html",
        lesson=lesson,
        text=lesson["text"],
        analysis=analysis,
        tokens=tokens,
    )
