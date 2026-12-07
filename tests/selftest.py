#!/usr/bin/env python3
"""端到端自测：通过 Flask 测试客户端 + 真实 SQLite 跑完整业务闭环。

覆盖：
  T1 多种切词（16 种）但逐字拼音一致 -> 可打印
  T2 读音分歧字位被标出；人工指定固定读音后 -> 恢复可打印
  T2b 切词不同导致的分歧（单词单读音、跨切词）
  T3 读法接不全 -> 标出缺口片段；补词后恢复
  T4 删除已选读音 -> 原处保留选择并提示；重选另一读音 -> 恢复打印
  T5 删除已选词 -> 选择行保留（外键置空+快照）；取消指定后靠自动切词恢复
  T6 删词后重新添加同面词并在原处重选 -> 恢复打印
  T7 校验：读音字数不符 / 重叠指定 / 词与片段不一致 -> 400
  T8 原生表单路径（建课、JSON 隐藏域加词、表单选指定）与页面渲染
  T9 首页、健康检查、404、打印阻断页/打印页内容
  T10 预习字音推荐：精确最少解（对拍暴力枚举）、跨篇共用、同字异音分开、
      篇内去重、已会清单入 SQLite、勾选保存后重算、改音后重算、
      校音问题暂停并指出课名且已记字音照留、6 篇/36 种边界、表单闭环、演示方案

运行：
  PYTHONPATH=/workspace:<flask-site> python3 tests/selftest.py
"""

from __future__ import annotations

import itertools
import json
import os
import random
import sqlite3
import sys
import tempfile
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
_VENDOR = os.path.join(ROOT, ".pydeps")
if os.path.isdir(_VENDOR) and _VENDOR not in sys.path:
    sys.path.insert(0, _VENDOR)

from app import create_app  # noqa: E402
from app.engine import analyze  # noqa: E402
from app.prep import (  # noqa: E402
    MAX_UNFAMILIAR_KINDS,
    PrepError,
    PrepLessonInput,
    build_prep_plan,
    parse_known_text,
    solve_min_teach,
)

PASS = 0
FAIL = 0
FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        FAILURES.append(f"{name} :: {detail}")
        print(f"  ✗ {name}  {detail}")


def section(title: str) -> None:
    print(f"\n=== {title} ===")


def main() -> int:
    tmpdir = tempfile.mkdtemp(prefix="pinyin-selftest-")
    db_path = os.path.join(tmpdir, "selftest.db")
    app = create_app({"DATABASE_PATH": db_path, "TESTING": True})
    client = app.test_client()

    def jpost(path: str, payload: dict):
        resp = client.post(path, json=payload)
        try:
            body = resp.get_json()
        except Exception:
            body = None
        return resp, body

    def form_post(path: str, data: dict, follow: bool = False):
        return client.post(path, data=data, follow_redirects=follow)

    def analysis(tid: int) -> dict:
        resp = client.get(f"/api/texts/{tid}/analysis")
        assert resp.status_code == 200, resp.data[:500]
        return resp.get_json()["analysis"]

    def add_word(tid: int, word: str, groups: list[list[str]]):
        resp, body = jpost(f"/texts/{tid}/words", {"word": word, "readings": groups})
        check(f"添加词「{word}」成功", resp.status_code == 200 and body and body.get("ok"),
              f"status={resp.status_code} body={body}")
        return body

    # ------------------------------------------------------------ T1
    section("T1 多种切词、拼音一致 -> 可打印")
    resp, body = jpost("/texts/create", {"title": "切词一致性", "content": "明天我们学习汉字。"})
    check("建课返回 id", resp.status_code == 200 and body.get("id"), str(body))
    t1 = body["id"]
    w_mt = add_word(t1, "明天", [["míng", "tiān"]])["word_id"]
    w_wm = add_word(t1, "我们", [["wǒ", "men"]])["word_id"]
    w_xx = add_word(t1, "学习", [["xué", "xí"]])["word_id"]
    w_hz = add_word(t1, "汉字", [["hàn", "zì"]])["word_id"]
    for ch, py in [("明", "míng"), ("天", "tiān"), ("我", "wǒ"), ("们", "men"),
                   ("学", "xué"), ("习", "xí"), ("汉", "hàn"), ("字", "zì")]:
        add_word(t1, ch, [[py]])

    a1 = analysis(t1)
    run1 = a1["runs"][0]
    expected_py = ["míng", "tiān", "wǒ", "men", "xué", "xí", "hàn", "zì"]
    check("analysis.printable=True", a1["printable"] is True, str(a1["blockers"]))
    check("存在多种切词（16 种）", run1["seg_count"] == 16, f"seg_count={run1['seg_count']}")
    check("完整读法 16 组", run1["reading_count"] == 16, f"reading_count={run1['reading_count']}")
    check("逐字拼音与预期一致", [p["pinyin"] for p in run1["positions"]] == expected_py,
          str([p["pinyin"] for p in run1["positions"]]))
    check("无分歧字位", all(not p["disagree"] for p in run1["positions"]))

    pr = client.get(f"/texts/{t1}/print")
    check("打印页 200", pr.status_code == 200)
    html = pr.get_data(as_text=True)
    check("打印页含拼音版式 p-han", 'class="p-han"' in html and "míng" in html, "缺少 p-han/拼音")
    check("可打印页不出现阻断页", "print-blocked" not in html and "无法打印" not in html)
    lp = client.get(f"/texts/{t1}").get_data(as_text=True)
    check("工作台渲染课文与拼音", "明天我们学习汉字" in lp and "xué" in lp and 'id="han-0"' in lp)

    # ------------------------------------------------------------ T2
    section("T2 读音分歧标出字位；指定读音后恢复")
    resp, body = jpost("/texts/create", {"title": "分歧课", "content": "长大"})
    t2 = body["id"]
    cw = add_word(t2, "长", [["cháng"], ["zhǎng"]])
    chang_wid = cw["word_id"]
    chang_rid_chang, chang_rid_zhang = cw["reading_ids"]
    da_wid = add_word(t2, "大", [["dà"]])["word_id"]

    a2 = analysis(t2)
    check("分歧时不可打印", a2["printable"] is False)
    r2 = a2["runs"][0]
    p_long = r2["positions"][0]
    check("标出「长」字位分歧", p_long["disagree"] and p_long["candidates"] == ["cháng", "zhǎng"],
          str(p_long))
    check("「大」仍唯一", r2["positions"][1]["pinyin"] == "dà")
    check("产生 conflict 阻断项", any(b["type"] == "conflict" and 0 in b.get("positions", [])
                                     for b in a2["blockers"]), str(a2["blockers"]))
    ph = client.get(f"/texts/{t2}/print").get_data(as_text=True)
    check("阻断打印页说明暂停", "无法打印" in ph and "cháng" in ph and "zhǎng" in ph)
    check("阻断页不输出拼音 sheet", 'class="p-han"' not in ph)

    resp, body = jpost(f"/texts/{t2}/selections", {
        "han_start": 0, "han_end": 1, "word_id": chang_wid, "reading_id": chang_rid_zhang})
    check("创建指定（长=zhǎng）成功", resp.status_code == 200 and body.get("ok"), str(body))
    sel2 = client.get(f"/api/texts/{t2}/analysis").get_json()["analysis"]["selections"][0]
    sid2 = sel2["id"]
    a2b = analysis(t2)
    check("指定后可打印", a2b["printable"] is True, str(a2b["blockers"]))
    check("指定后「长」取 zhǎng", a2b["runs"][0]["positions"][0]["pinyin"] == "zhǎng")
    ph2 = client.get(f"/texts/{t2}/print").get_data(as_text=True)
    check("恢复后打印页含 zhǎng 且无 cháng 分歧", "zhǎng" in ph2 and 'class="p-han"' in ph2)

    # ------------------------------------------------------------ T2b
    section("T2b 跨切词分歧（每个词只有单组读音）")
    words_b = [
        {"id": 1, "text": "长", "readings": [{"id": 1, "pinyin": ["cháng"]}]},
        {"id": 2, "text": "大", "readings": [{"id": 2, "pinyin": ["dà"]}]},
        {"id": 3, "text": "长大", "readings": [{"id": 3, "pinyin": ["zhǎng", "dà"]}]},
    ]
    ab = analyze("长大", words_b, [])
    check("跨切词导致「长」分歧", (not ab["printable"]) and
          ab["runs"][0]["positions"][0]["candidates"] == ["cháng", "zhǎng"],
          str(ab["runs"][0]["positions"][0]))
    # 指定用「长大」词及其读音后一致
    sel_b = [{"id": 9, "han_start": 0, "han_end": 2, "span_text": "长大",
              "word_snapshot": "长大", "reading_snapshot": ["zhǎng", "dà"],
              "word": words_b[2], "reading": words_b[2]["readings"][0]}]
    abb = analyze("长大", words_b, sel_b)
    check("指定「长大」后拼音唯一", abb["printable"] and
          [p["pinyin"] for p in abb["runs"][0]["positions"]] == ["zhǎng", "dà"],
          str(abb["blockers"]))

    # ------------------------------------------------------------ T3
    section("T3 读法接不全 -> 标片段；补词恢复")
    resp, body = jpost("/texts/create", {"title": "接不全", "content": "小猫吃鱼。"})
    t3 = body["id"]
    add_word(t3, "小猫", [["xiǎo", "māo"]])
    add_word(t3, "鱼", [["yú"]])
    a3 = analysis(t3)
    check("缺口时不可打印", a3["printable"] is False)
    gaps = a3["runs"][0]["gaps"]
    check("缺口片段定位为「吃」(字位 3)", len(gaps) == 1 and gaps[0]["text"] == "吃"
          and gaps[0]["start_hi"] == 2 and gaps[0]["end_hi"] == 3, str(gaps))
    check("有 coverage 阻断项", any(b["type"] == "coverage" and b["fragment"] == "吃"
                                      for b in a3["blockers"]))
    lp3 = client.get(f"/texts/{t3}").get_data(as_text=True)
    check("工作台 HTML 标出 is-gap 与「吃」", "is-gap" in lp3 and ">吃<" in lp3
          and "读法接不全" in lp3)
    add_word(t3, "吃", [["chī"]])
    a3b = analysis(t3)
    check("补「吃」后可打印", a3b["printable"] is True, str(a3b["blockers"]))
    check("拼音序列 xiǎo māo chī yú",
          [p["pinyin"] for p in a3b["runs"][0]["positions"]] == ["xiǎo", "māo", "chī", "yú"])
    check("打印页恢复", 'class="p-han"' in client.get(f"/texts/{t3}/print").get_data(as_text=True))

    # ------------------------------------------------------------ T4
    section("T4 删除已选读音 -> 保留选择 -> 重选恢复")
    resp = client.post(f"/readings/{chang_rid_zhang}/delete", json={})
    check("删除读音组请求成功", resp.status_code == 200 and resp.get_json().get("ok"),
          f"status={resp.status_code}")
    dbconn = sqlite3.connect(db_path)
    dbconn.row_factory = sqlite3.Row
    row = dbconn.execute("SELECT * FROM manual_selections WHERE id=?", (sid2,)).fetchone()
    check("选择行仍在原处（未被级联删除）", row is not None and row["han_start"] == 0
          and row["han_end"] == 1 and row["span_text"] == "长")
    check("reading_id 已置空、读音快照保留", row["reading_id"] is None
          and json.loads(row["reading_snapshot"]) == ["zhǎng"])
    check("word_id 仍在", row["word_id"] == chang_wid)
    dbconn.close()

    a4 = analysis(t2)
    kinds = [(b.get("kind"), b.get("selection_id")) for b in a4["blockers"]]
    check("分析报告 reading_deleted 失效选择", ("reading_deleted", sid2) in kinds, str(kinds))
    check("失效时整篇不可打印", a4["printable"] is False)
    lp4 = client.get(f"/texts/{t2}").get_data(as_text=True)
    check("工作台保留原处卡片并提示重选/取消",
          "sel-stale-card" in lp4 and "data-reselect=\"%d\"" % sid2 in lp4
          and "已删除" in lp4 and "取消指定" in lp4)
    pp4 = client.get(f"/texts/{t2}/print").get_data(as_text=True)
    check("打印页保持暂停", "无法打印" in pp4 and 'class="p-han"' not in pp4)

    resp, body = jpost(f"/selections/{sid2}/update",
                       {"word_id": chang_wid, "reading_id": chang_rid_chang})
    check("重选另一读音成功", resp.status_code == 200 and body.get("ok"), str(body))
    a4b = analysis(t2)
    check("重选后恢复打印", a4b["printable"] is True, str(a4b["blockers"]))
    check("字位拼音变为 cháng", a4b["runs"][0]["positions"][0]["pinyin"] == "cháng")
    check("打印页恢复输出", 'class="p-han"' in client.get(f"/texts/{t2}/print").get_data(as_text=True))

    # ------------------------------------------------------------ T5
    section("T5 删除已选词 -> 选择保留 -> 取消后自动切词恢复")
    resp, body = jpost("/texts/create", {"title": "删词恢复", "content": "明天学习。"})
    t5 = body["id"]
    w_mt5 = add_word(t5, "明天", [["míng", "tiān"]])["word_id"]
    w_xx5 = add_word(t5, "学习", [["xué", "xí"]])["word_id"]
    # 取「学习」第一组读音 id 用于人工指定
    dbconn = sqlite3.connect(db_path)
    xx_rid = dbconn.execute("SELECT id FROM readings WHERE word_id=? ORDER BY id LIMIT 1",
                            (w_xx5,)).fetchone()[0]
    for ch, py in [("明", "míng"), ("天", "tiān"), ("学", "xué"), ("习", "xí")]:
        add_word(t5, ch, [[py]])
    dbconn.close()

    resp, body = jpost(f"/texts/{t5}/selections",
                       {"han_start": 2, "han_end": 4, "word_id": w_xx5, "reading_id": xx_rid})
    check("在「学习」处创建指定", resp.status_code == 200 and body.get("ok"), str(body))
    sid5 = analysis(t5)["selections"][-1]["id"]
    check("带指定时可打印", analysis(t5)["printable"] is True)

    resp, body = jpost(f"/words/{w_xx5}/delete", {})
    check("删除已选词语成功", resp.status_code == 200 and body.get("ok"), str(body))

    dbconn = sqlite3.connect(db_path)
    dbconn.row_factory = sqlite3.Row
    row = dbconn.execute("SELECT * FROM manual_selections WHERE id=?", (sid5,)).fetchone()
    check("删词后选择行保留在原处", row is not None and row["han_start"] == 2 and row["han_end"] == 4
          and row["span_text"] == "学习" and row["word_snapshot"] == "学习")
    check("外键置空 word_id/reading_id", row["word_id"] is None and row["reading_id"] is None)
    check("读音快照保留", json.loads(row["reading_snapshot"]) == ["xué", "xí"])
    word_gone = dbconn.execute("SELECT 1 FROM words WHERE id=?", (w_xx5,)).fetchone() is None
    check("词行确实删除", word_gone)
    dbconn.close()

    a5 = analysis(t5)
    check("报告 word_deleted", any(b.get("kind") == "word_deleted" and b.get("selection_id") == sid5
                                  for b in a5["blockers"]), str(a5["blockers"]))
    check("失效选择阻断打印", a5["printable"] is False)
    lp5 = client.get(f"/texts/{t5}").get_data(as_text=True)
    check("原处保留「学习」选择与重选/取消入口",
          "sel-stale-card" in lp5 and "「学习」" in lp5
          and f'data-reselect="{sid5}"' in lp5 and "已从词表删除" in lp5)

    resp, body = jpost(f"/selections/{sid5}/delete", {})
    check("取消失效指定成功", resp.status_code == 200 and body.get("ok"), str(body))
    a5b = analysis(t5)
    check("取消后靠自动切词恢复打印（明天/学/习 切分一致）", a5b["printable"] is True,
          str(a5b["blockers"]))
    check("恢复后拼音正确",
          [p["pinyin"] for p in a5b["runs"][0]["positions"]] == ["míng", "tiān", "xué", "xí"],
          str([p["pinyin"] for p in a5b["runs"][0]["positions"]]))
    check("打印页恢复", 'class="p-han"' in client.get(f"/texts/{t5}/print").get_data(as_text=True))

    # ------------------------------------------------------------ T6
    section("T6 删词后重新添加同面词并在原处重选 -> 恢复")
    resp, body = jpost("/texts/create", {"title": "删词重选", "content": "汉字"})
    t6 = body["id"]
    hz = add_word(t6, "汉字", [["hàn", "zì"]])
    w_hz6, r_hz6 = hz["word_id"], hz["reading_ids"][0]
    resp, body = jpost(f"/texts/{t6}/selections",
                       {"han_start": 0, "han_end": 2, "word_id": w_hz6, "reading_id": r_hz6})
    sid6 = analysis(t6)["selections"][-1]["id"]
    check("T6 初始可打印", analysis(t6)["printable"] is True)

    jpost(f"/words/{w_hz6}/delete", {})
    check("删词后阻断", analysis(t6)["printable"] is False)

    hz2 = add_word(t6, "汉字", [["hàn", "zì"]])
    w_hz6b, r_hz6b = hz2["word_id"], hz2["reading_ids"][0]
    check("重新添加同面词得到新 id", w_hz6b != w_hz6)
    resp, body = jpost(f"/selections/{sid6}/update",
                       {"word_id": w_hz6b, "reading_id": r_hz6b})
    check("在原处重选到新词/新读音成功", resp.status_code == 200 and body.get("ok"), str(body))
    a6 = analysis(t6)
    check("重选后恢复打印", a6["printable"] is True, str(a6["blockers"]))
    check("拼音 hàn zì", [p["pinyin"] for p in a6["runs"][0]["positions"]] == ["hàn", "zì"])

    # ------------------------------------------------------------ T7
    section("T7 输入与约束校验")
    resp, body = jpost(f"/texts/{t1}/words", {"word": "错误", "readings": [["cuò", "wù", "duō"]]})
    check("读音音节数与字数不符 -> 400", resp.status_code == 400 and not body.get("ok"), str(body))
    resp, body = jpost(f"/texts/{t1}/words", {"word": "abc", "readings": [["a"]]})
    check("非汉字词 -> 400", resp.status_code == 400, str(body))
    resp, body = jpost("/texts/create", {"title": "校验课", "content": "一二三"})
    t7 = body["id"]
    w_1 = add_word(t7, "一", [["yī"]])["word_id"]
    w_2 = add_word(t7, "二", [["èr"]])["word_id"]
    w_3 = add_word(t7, "三", [["sān"]])["word_id"]
    w_12 = add_word(t7, "一二", [["yī", "èr"]])["word_id"]
    w_23 = add_word(t7, "二三", [["èr", "sān"]])["word_id"]
    resp, body = jpost(f"/texts/{t7}/selections",
                       {"han_start": 0, "han_end": 1, "word_id": w_1})
    check("合法指定（仅用词）成功", resp.status_code == 200, str(body))
    resp, body = jpost(f"/texts/{t7}/selections",
                       {"han_start": 0, "han_end": 2, "word_id": w_12})
    check("与已有指定重叠 -> 400", resp.status_code == 400 and "重叠" in body.get("error", ""), str(body))
    resp, body = jpost(f"/texts/{t7}/selections",
                       {"han_start": 1, "han_end": 3, "word_id": w_23})
    check("相邻不重叠的指定 -> 成功", resp.status_code == 200 and body.get("ok"), str(body))
    resp, body = jpost(f"/texts/{t7}/selections",
                       {"han_start": 0, "han_end": 2, "word_id": w_23})
    check("词面与片段不一致 -> 400", resp.status_code == 400 and "不一致" in body.get("error", ""), str(body))
    resp, body = jpost(f"/texts/{t7}/selections",
                       {"han_start": 0, "han_end": 1, "word_id": 999999})
    check("不存在的词 -> 400", resp.status_code == 400, str(body))
    # 两个相邻指定（[0,1] 一 与 [1,3] 二三）+ 词表完整 -> 仍可打印
    check("相邻指定互不冲突且可打印", analysis(t7)["printable"] is True,
          str(analysis(t7)["blockers"]))
    # 跨标点锚点
    resp, body = jpost("/texts/create", {"title": "跨段", "content": "你好。再见"})
    t7b = body["id"]
    add_word(t7b, "你好", [["nǐ", "hǎo"]])
    add_word(t7b, "再见", [["zài", "jiàn"]])
    resp, body = jpost(f"/texts/{t7b}/selections",
                       {"han_start": 1, "han_end": 3, "word_id": 0})
    check("跨过标点的锚点 -> 400（或词校验先失败）", resp.status_code == 400, str(body))
    check("跨段课文本身可打印", analysis(t7b)["printable"] is True)

    # ------------------------------------------------------------ T8
    section("T8 原生表单路径（无 JS 的 POST + PRG）")
    resp = form_post("/texts/create", {"title": "表单建课", "content": "山水"})
    check("表单建课 302 跳转", resp.status_code == 302 and "/texts/" in resp.headers.get("Location", ""),
          f"status={resp.status_code}")
    t8 = int(resp.headers["Location"].rstrip("/").split("/")[-1])
    # JS 风格隐藏域 readings_json
    resp = form_post(f"/texts/{t8}/words", {
        "word": "山水",
        "readings_json": json.dumps([["shān", "shuǐ"]], ensure_ascii=False),
    })
    check("表单 + readings_json 加词 302", resp.status_code == 302, f"status={resp.status_code}")
    # 批量文本域兜底
    resp = form_post(f"/texts/{t8}/words", {
        "word": "山",
        "readings_text": "shān\n",
    })
    check("批量文本域加词 302", resp.status_code == 302, f"status={resp.status_code}")
    dbconn = sqlite3.connect(db_path)
    w_ss = dbconn.execute("SELECT id FROM words WHERE text_id=? AND word='山水'", (t8,)).fetchone()[0]
    dbconn.close()
    resp = form_post(f"/texts/{t8}/selections", {
        "han_start": 0, "han_end": 2, "word_id": str(w_ss), "reading_id": "",
    })
    check("表单选指定（reading_id 空=仅用词）302", resp.status_code == 302, f"status={resp.status_code}")
    page = client.get(f"/texts/{t8}").get_data(as_text=True)
    check("表单后工作台出现指定卡片", "人工指定（1）" in page and "仅固定用词" in page)
    check("表单路径分析可打印", analysis(t8)["printable"] is True)
    # 表单校验失败应 flash 并重定向（302 回工作台），不是 500
    resp = form_post(f"/texts/{t8}/words", {"word": "坏", "readings_text": "a b c"})
    check("表单校验失败仍 302（flash 错误）", resp.status_code == 302, f"status={resp.status_code}")
    flash_page = client.get(f"/texts/{t8}").get_data(as_text=True)
    check("错误提示出现在页面", "必须逐字对应" in flash_page)

    # ------------------------------------------------------------ T9
    section("T9 首页 / 健康检查 / 404 / 示例课")
    resp = client.get("/healthz")
    check("/healthz 200 ok", resp.status_code == 200 and resp.get_json().get("ok") is True)
    home = client.get("/").get_data(as_text=True)
    check("首页列出课文", "切词一致性" in home and "表单建课" in home and "我的课文" in home)
    check("首页有新建表单与示例入口", 'action="/texts/create"' in home
          and 'action="/texts/example"' in home)
    check("不存在课文 -> 404", client.get("/texts/999999").status_code == 404)
    check("不存在打印页 -> 404", client.get("/texts/999999/print").status_code == 404)

    resp, body = jpost("/texts/example", {})
    check("示例课接口创建", resp.status_code == 200 and body.get("id"), str(body))
    te = body["id"]
    ae = analysis(te)
    check("示例课开箱可打印（含示范指定）", ae["printable"] is True, str(ae["blockers"]))
    check("示例课有多种切词", ae["runs"][0]["seg_count"] >= 2)
    ep = client.get(f"/texts/{te}/print").get_data(as_text=True)
    check("示例课打印页含拼音", "míng" in ep and 'class="p-han"' in ep)
    # 示例课走表单按钮也能创建
    resp = form_post("/texts/example", {})
    check("表单载入示例课 302", resp.status_code == 302 and "/texts/" in resp.headers["Location"])

    # ------------------------------------------------------------ T10
    section("T10 预习字音推荐：精确最少解 / 跨篇共用 / 异音分开 / 入库重算")

    # T10a 纯求解器：随机小例与暴力枚举对拍（最优大小 + 字典序最小等优解）
    def brute_optimal(memberships, needs, keys):
        n = len(memberships)
        m = len(needs)
        for r in range(n + 1):
            cands = []
            for comb in itertools.combinations(range(n), r):
                cnt = [0] * m
                for i in comb:
                    for l in memberships[i]:
                        cnt[l] += 1
                if all(cnt[l] >= needs[l] for l in range(m)):
                    cands.append(tuple(comb))
            if cands:
                return min(cands, key=lambda c: [keys[i] for i in c])
        return None

    rng = random.Random(20261207)
    for case in range(120):
        n = rng.randint(0, 9)
        m = rng.randint(1, 4)
        mem = []
        for _ in range(n):
            ms = tuple(l for l in range(m) if rng.random() < 0.45)
            if not ms and rng.random() < 0.5:
                ms = (rng.randrange(m),)
            mem.append(ms)
        avail = [0] * m
        for ms in mem:
            for l in ms:
                avail[l] += 1
        needs = [rng.randint(0, avail[l]) for l in range(m)]
        keys = sorted(f"字{i}|y{i}" for i in range(n))
        got = solve_min_teach(mem, needs)
        want = brute_optimal(mem, needs, keys)
        if want is None:
            check(f"求解器对拍 case{case} 不可行返回 None", got is None)
        else:
            check(f"求解器对拍 case{case} 最优且字典序最小",
                  got is not None and tuple(got) == want,
                  f"mem={mem} needs={needs} got={got} want={want}")

    # T10b 已会文本解析：多种分隔符、去重、注释、汉字充当拼音报错
    pairs, errs = parse_known_text(
        "# 注释行\n长 zhǎng\n天,tiān\n了=le\n山，shān\n水；shuǐ\n长zhǎng\n\n"
    )
    check("已会文本多格式解析并去重",
          pairs == [("长", "zhǎng"), ("天", "tiān"), ("了", "le"),
                    ("山", "shān"), ("水", "shuǐ")], str(pairs) + str(errs))
    pairs_bad, errs_bad = parse_known_text("坏行\n")
    check("两个汉字漏分隔 -> 格式错误", pairs_bad == [] and len(errs_bad) == 1
          and "汉字" in errs_bad[0], str((pairs_bad, errs_bad)))

    # T10c 工作台页面与空状态
    prep_page = client.get("/prep")
    ph = prep_page.get_data(as_text=True)
    check("预习工作台 GET 200", prep_page.status_code == 200)
    check("工作台含标题/选择表单/已会文本域/演示入口",
          "预习字音推荐工作台" in ph and 'name="text_ids"' in ph
          and 'name="known_text"' in ph and 'action="/prep/demo"' in ph
          and "最多勾选" in ph, ph[:200])
    check("导航栏有预习推荐入口", 'href="/prep"' in ph and "预习推荐" in ph)

    # 跨篇共用链：A=明天{明,天} B=天上{天,上} C=上山{上,山}
    resp, body = jpost("/texts/create", {"title": "预习链A 明天", "content": "明天"})
    la = body["id"]
    add_word(la, "明", [["míng"]])
    add_word(la, "天", [["tiān"]])
    resp, body = jpost("/texts/create", {"title": "预习链B 天上", "content": "天上"})
    lb = body["id"]
    add_word(lb, "天", [["tiān"]])
    w_shang_b = add_word(lb, "上", [["shàng"]])
    resp, body = jpost("/texts/create", {"title": "预习链C 上山", "content": "上山"})
    lc = body["id"]
    add_word(lc, "上", [["shàng"]])
    add_word(lc, "山", [["shān"]])
    check("三篇链状课文均校定可推荐",
          all(analysis(t)["printable"] for t in (la, lb, lc)))

    resp, plan_body = jpost("/prep/plan", {
        "text_ids": [la, lb, lc],
        "caps": {str(la): 1, str(lb): 0, str(lc): 1},
    })
    plan = plan_body.get("plan") if plan_body else None
    check("跨篇链推荐 200", resp.status_code == 200 and plan is not None, str(plan_body))
    if plan:
        check("跨篇链合并去重后合计 4 种陌生字音（天/上跨篇共用）",
              plan["unfamiliar_total"] == 4, str(plan["unfamiliar_total"]))
        check("三篇各自陌生数之和为 6（跨篇重复在合计中只算一次）",
              sum(v["unfamiliar_count"] for v in plan["lessons"]) == 6,
              str([v["unfamiliar_count"] for v in plan["lessons"]]))
        check("最少预教数 = 2（天/上跨篇共用）", plan["teach_count"] == 2, str(plan["teach_count"]))
        check("清单键为字典序最小的 [上|shàng, 天|tiān]",
              plan["teach_keys"] == ["上|shàng", "天|tiān"], str(plan["teach_keys"]))
        key_items = {it["key"]: it for it in plan["items"]}
        check("天 tiān 同时覆盖 A/B 两篇",
              key_items["天|tiān"]["lessons"] == [la, lb] and key_items["天|tiān"]["shared"],
              str(key_items["天|tiān"]))
        check("上 shàng 同时覆盖 B/C 两篇",
              key_items["上|shàng"]["lessons"] == [lb, lc] and key_items["上|shàng"]["shared"],
              str(key_items["上|shàng"]))
        lv = {v["id"]: v for v in plan["lessons"]}
        check("B 篇上限 0 -> 预教后剩余 0", lv[lb]["remaining_after"] == 0 and lv[lb]["cap_met"])
        check("A 篇预教后剩「明」1 个 <= 上限 1", lv[la]["remaining_after"] == 1 and lv[la]["cap_met"])
        check("C 篇预教后剩「山」1 个 <= 上限 1", lv[lc]["remaining_after"] == 1 and lv[lc]["cap_met"])
        check("所有篇均满足上限", plan["all_caps_met"] is True)
    state_api = client.get("/api/prep").get_json()
    check("配置已持久化（供勾选保存后重算）",
          state_api["config"] is not None and state_api["config"]["text_ids"] == [la, lb, lc],
          str(state_api.get("config")))
    ph_chain = client.get("/prep").get_data(as_text=True)
    check("推荐页渲染勾选项与跨篇徽章",
          'name="taught"' in ph_chain and 'value="上|shàng"' in ph_chain
          and "跨 2 篇共用" in ph_chain and "每篇上限核对" in ph_chain)
    lp_a = client.get(f"/texts/{la}").get_data(as_text=True)
    check("课文工作台有「加入预习推荐」表单",
          'action="/prep/plan"' in lp_a and "加入预习推荐" in lp_a)

    # T10d 同字异音分开算 + 篇内同字同音去重：「长，长，长」三次出现，
    # 两处 zhǎng 一处 cháng，用三条相邻（不重叠、跨标点段）指定校定。
    resp, body = jpost("/texts/create", {"title": "异音课 长长长", "content": "长，长，长"})
    ld = body["id"]
    cw_d = add_word(ld, "长", [["cháng"], ["zhǎng"]])
    wid_chang_d = cw_d["word_id"]
    rid_chang_d, rid_zhang_d = cw_d["reading_ids"]
    r_dup, _ = jpost(f"/texts/{ld}/words", {"word": "长", "readings": [["cháng"]]})
    check("同面词不可重复添加", r_dup.status_code == 400)
    for hs, he, rid in [(0, 1, rid_zhang_d), (1, 2, rid_chang_d), (2, 3, rid_zhang_d)]:
        rr, bb = jpost(f"/texts/{ld}/selections",
                       {"han_start": hs, "han_end": he, "word_id": wid_chang_d, "reading_id": rid})
        check(f"异音课指定字位 [{hs},{he}) 成功", rr.status_code == 200 and bb.get("ok"), str(bb))
    ad = analysis(ld)
    check("三处「长」经三条指定后整篇可打印", ad["printable"] is True, str(ad["blockers"]))
    seq = []
    for run in ad["runs"]:
        seq.extend(p["pinyin"] for p in run["positions"])
    check("按段收集的字位读音序列为 zhǎng cháng zhǎng", seq == ["zhǎng", "cháng", "zhǎng"], str(seq))
    resp, pb = jpost("/prep/plan", {"text_ids": [ld], "caps": {str(ld): 0}})
    pd = pb.get("plan") if pb else None
    check("同字异音场景推荐 200", resp.status_code == 200 and pd is not None, str(pb))
    if pd:
        check("篇内去重后只有 2 种 (长,音)（zhǎng 两次算一次）",
              pd["unfamiliar_total"] == 2 and pd["lessons"][0]["pair_count"] == 2,
              str(pd["unfamiliar_total"]))
        check("同字异音拆成两个独立条目且都要教（上限 0）",
              pd["teach_count"] == 2
              and set(pd["teach_keys"]) == {"长|cháng", "长|zhǎng"},
              str(pd["teach_keys"]))

    # T10e 手填已会字音 -> SQLite；重算时这些条目被排除
    resp, body = jpost("/prep/known", {"known_text": "明 míng\n山 shān\n"})
    check("批量保存已会字音 200", resp.status_code == 200 and len(body.get("saved", [])) == 2, str(body))
    dbconn = sqlite3.connect(db_path)
    dbconn.row_factory = sqlite3.Row
    rows_known = {
        (r["hanzi"], r["pinyin"]): r["source"]
        for r in dbconn.execute("SELECT hanzi,pinyin,source FROM known_pronunciations")
    }
    check("已会清单按显示的字和音入库（明 míng / 山 shān，manual）",
          rows_known.get(("明", "míng")) == "manual" and rows_known.get(("山", "shān")) == "manual",
          str(rows_known))
    dbconn.close()

    resp, pb = jpost("/prep/plan", {
        "text_ids": [la, lb, lc],
        "caps": {str(la): 1, str(lb): 0, str(lc): 1},
    })
    plan_e = pb.get("plan")
    check("填入已会后重算：合计陌生降到 2（天/上）",
          plan_e and plan_e["unfamiliar_total"] == 2, str(plan_e and plan_e["unfamiliar_total"]))
    check("B 篇上限 0 仍强制教 天/上 两个",
          plan_e and plan_e["teach_keys"] == ["上|shàng", "天|tiān"],
          str(plan_e and plan_e["teach_keys"]))

    # T10f 勾选实际教过的项 -> recommend 入库 -> 重算为空
    resp, body = jpost("/prep/taught", {"items": [
        {"hanzi": "上", "pinyin": "shàng"}, {"ch": "天", "pinyin": "tiān"}]})
    check("勾选保存已教项 200", resp.status_code == 200 and body.get("ok"), str(body))
    plan_f = body.get("plan")
    check("保存后按当前读音重算 -> 无需再教（0 项）",
          plan_f is not None and plan_f["teach_count"] == 0 and plan_f["all_caps_met"],
          str(plan_f and plan_f["teach_count"]))
    dbconn = sqlite3.connect(db_path)
    dbconn.row_factory = sqlite3.Row
    src_map = {
        (r["hanzi"], r["pinyin"]): r["source"]
        for r in dbconn.execute("SELECT hanzi,pinyin,source FROM known_pronunciations")
    }
    check("勾选项以 source=recommend 存入且键与清单显示一致",
          src_map.get(("上", "shàng")) == "recommend" and src_map.get(("天", "tiān")) == "recommend",
          str(src_map))
    dbconn.close()
    ph_done = client.get("/prep").get_data(as_text=True)
    check("重算为空时页面显示无需预教", "无需再提前教" in ph_done and 'name="taught"' not in ph_done)

    # T10g 改音后重算：把 B 课「上」的读音 shàng 改为 shǎng（删旧组+加新组）。
    # C 课是独立词表，其「上」仍是 shàng 且已会；已记下的 shàng 行必须照留。
    dbconn = sqlite3.connect(db_path)
    dbconn.row_factory = sqlite3.Row
    wid_shang_b = dbconn.execute(
        "SELECT id FROM words WHERE text_id=? AND word='上'", (lb,)).fetchone()["id"]
    rid_shang_b = dbconn.execute(
        "SELECT id FROM readings WHERE word_id=? ORDER BY id LIMIT 1", (wid_shang_b,)).fetchone()["id"]
    dbconn.close()
    resp = client.post(f"/readings/{rid_shang_b}/delete", json={})
    check("删除 B 课「上」旧读音组", resp.status_code == 200)
    resp, body = jpost(f"/words/{wid_shang_b}/readings", {"pinyin": ["shǎng"]})
    check("为 B 课「上」添加新读音 shǎng", resp.status_code == 200 and body.get("ok"), str(body))
    seq_b = [p["pinyin"] for p in analysis(lb)["runs"][0]["positions"]]
    check("B 课当前校定读音变为 tiān / shǎng 且仍可打印",
          seq_b == ["tiān", "shǎng"] and analysis(lb)["printable"], str(seq_b))
    state_now = client.get("/api/prep").get_json()
    plan_g = state_now.get("plan")
    check("改音后 GET /api/prep 用各篇当前读音重算",
          state_now["ok"] and plan_g is not None and plan_g["teach_count"] == 1,
          str(state_now.get("code")))
    if plan_g:
        check("新清单只含改音后的「上|shǎng」（旧 shàng 不再匹配）",
              plan_g["teach_keys"] == ["上|shǎng"]
              and plan_g["teach_items"][0]["lessons"] == [lb],
              str(plan_g["teach_keys"]))
    dbconn = sqlite3.connect(db_path)
    dbconn.row_factory = sqlite3.Row
    old_row = dbconn.execute(
        "SELECT source FROM known_pronunciations WHERE hanzi='上' AND pinyin='shàng'"
    ).fetchone()
    n_known_before = dbconn.execute("SELECT COUNT(*) FROM known_pronunciations").fetchone()[0]
    dbconn.close()
    check("改音后旧的已记字音「上 shàng」仍照留", old_row is not None and old_row["source"] == "recommend")
    resp, body = jpost("/prep/taught", {"items": [{"ch": "上", "pinyin": "shǎng"}]})
    check("勾选新读音 shǎng 保存成功", resp.status_code == 200 and body.get("ok"), str(body))
    check("保存新音后重算 again -> 0 项",
          body.get("plan") and body["plan"]["teach_count"] == 0, str(body.get("plan")))
    dbconn = sqlite3.connect(db_path)
    n_shang_variants = dbconn.execute(
        "SELECT COUNT(*) FROM known_pronunciations WHERE hanzi='上' AND pinyin IN ('shàng','shǎng')"
    ).fetchone()[0]
    n_known_after = dbconn.execute("SELECT COUNT(*) FROM known_pronunciations").fetchone()[0]
    dbconn.close()
    check("同字异音在已会清单分两行保存（shàng/shǎng），旧行未被覆盖",
          n_shang_variants == 2 and n_known_after == n_known_before + 1,
          f"variants={n_shang_variants} before={n_known_before} after={n_known_after}")

    # T10h 所选课文有校音问题 -> 指出课名并暂停推荐；已记字音照留（JSON + 表单）
    resp, body = jpost("/texts/create", {"title": "待校课 小猫吃鱼", "content": "小猫吃鱼。"})
    le = body["id"]
    add_word(le, "小猫", [["xiǎo", "māo"]])
    add_word(le, "鱼", [["yú"]])
    check("待校课存在覆盖缺口（缺「吃」）", analysis(le)["printable"] is False)
    dbconn = sqlite3.connect(db_path)
    known_count_before_block = dbconn.execute("SELECT COUNT(*) FROM known_pronunciations").fetchone()[0]
    dbconn.close()
    resp, pb = jpost("/prep/plan", {
        "text_ids": [la, le],
        "caps": {str(la): 1, str(le): 3},
    })
    check("含校音问题的选择 -> 409 calibration_blocked",
          resp.status_code == 409 and pb.get("code") == "calibration_blocked", str(pb))
    check("响应指出问题课名《待校课 小猫吃鱼》",
          bool(pb.get("blocked_lessons")) and pb["blocked_lessons"][0]["id"] == le
          and "待校课" in pb["blocked_lessons"][0]["title"]
          and "校音问题" in pb.get("error", ""), str(pb.get("blocked_lessons")))
    dbconn = sqlite3.connect(db_path)
    known_count_after_block = dbconn.execute("SELECT COUNT(*) FROM known_pronunciations").fetchone()[0]
    dbconn.close()
    check("暂停推荐不删除任何已记字音", known_count_after_block == known_count_before_block,
          f"{known_count_before_block} -> {known_count_after_block}")

    resp = form_post("/prep/plan", {"text_ids": [str(la), str(le)]})
    check("表单提交含问题课 -> 302 回工作台", resp.status_code == 302
          and resp.headers["Location"].endswith("/prep#plan-result"),
          f"status={resp.status_code} loc={resp.headers.get('Location')}")
    ph_block = client.get("/prep").get_data(as_text=True)
    check("GET /prep 持久展示问题课名与暂停面板",
          "待校课 小猫吃鱼" in ph_block and "推荐已暂停" in ph_block
          and "已经记下的已会字音保存在 SQLite" in ph_block
          and 'href="/texts/%d"' % le in ph_block)
    check("暂停时不渲染预教勾选清单", 'name="taught"' not in ph_block)
    api_block = client.get("/api/prep")
    check("/api/prep 对问题配置返回 409 与 blocked_lessons",
          api_block.status_code == 409 and api_block.get_json()["blocked_lessons"][0]["id"] == le)

    # T10i 数量与输入边界
    resp, body = jpost("/prep/plan", {"text_ids": [1, 2, 3, 4, 5, 6, 7]})
    check("选 7 篇 -> 400 too_many_lessons",
          resp.status_code == 400 and body.get("code") == "too_many_lessons", str(body))
    resp, body = jpost("/prep/plan", {"text_ids": []})
    check("不选课文 -> 400 no_selection",
          resp.status_code == 400 and body.get("code") == "no_selection", str(body))
    for bad_cap in ["abc", "-1", "40", "36.5"]:
        resp, body = jpost("/prep/plan", {"text_ids": [la], "caps": {str(la): bad_cap}})
        check(f"非法上限 {bad_cap!r} -> 400 bad_cap",
              resp.status_code == 400 and body.get("code") == "bad_cap", str(body))
    resp, body = jpost("/prep/plan", {"text_ids": [999999]})
    check("不存在的课文 -> 404 lesson_missing",
          resp.status_code == 404 and body.get("code") == "lesson_missing", str(body))
    resp, body = jpost("/prep/taught", {"items": []})
    check("勾选保存空列表 -> 400", resp.status_code == 400 and not body.get("ok"), str(body))

    # T10j 36 种容量边界（纯引擎 + 纯推荐装配）
    pool = "一二三四五六七八九十百千万亿甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉戌亥乾坤龙凤虎鹿鹤"
    chars37 = list(dict.fromkeys(pool))[:37]
    check("容量边界构造出 37 个互不相同汉字", len(chars37) == 37, str(len(chars37)))
    words37 = [
        {"id": 1000 + i, "text": ch, "readings": [{"id": 2000 + i, "pinyin": [f"py{i:02d}"]}]}
        for i, ch in enumerate(chars37)
    ]
    a37 = analyze("".join(chars37), words37, [])
    check("37 字单字词课文可校定", a37["printable"], str(a37["blockers"]))
    try:
        build_prep_plan([PrepLessonInput(id=901, title="容量37", cap=0, analysis=a37)], [])
        check("37 种陌生 -> capacity_exceeded", False, "未抛错")
    except PrepError as exc:
        check("37 种陌生 -> capacity_exceeded 且带计数",
              exc.code == "capacity_exceeded" and exc.payload.get("unfamiliar_count") == 37
              and exc.payload.get("limit") == MAX_UNFAMILIAR_KINDS, str(exc))
    chars36 = chars37[:36]
    words36 = [
        {"id": 1000 + i, "text": ch, "readings": [{"id": 2000 + i, "pinyin": [f"py{i:02d}"]}]}
        for i, ch in enumerate(chars36)
    ]
    a36 = analyze("".join(chars36), words36, [])
    plan36 = build_prep_plan([PrepLessonInput(id=902, title="容量36", cap=0, analysis=a36)], [])
    check("恰好 36 种 -> 正常精确求解且上限 0 时全教 36 项",
          plan36["unfamiliar_total"] == 36 and plan36["teach_count"] == 36,
          str(plan36["teach_count"]))

    # T10k 一键演示方案 + 表单勾选闭环。
    # 演示方案的 5 项清单依赖「全新数据库」（已会清单是班级全局的，前面 T10c–T10g
    # 已在主库写入 天/上 等；真实 Docker 首启挂载空 data 卷时即全新状态），
    # 因此这里另起一个临时库的 app/client 验证开箱演示效果。
    demo_dir = tempfile.mkdtemp(prefix="pinyin-demo-")
    demo_db = os.path.join(demo_dir, "demo.db")
    demo_app = create_app({"DATABASE_PATH": demo_db, "TESTING": True})
    demo_client = demo_app.test_client()

    def djpost(path: str, payload: dict):
        resp = demo_client.post(path, json=payload)
        return resp, resp.get_json()

    resp, body = djpost("/prep/demo", {})
    check("演示方案接口 200 且建 4 篇", resp.status_code == 200 and len(body.get("text_ids", [])) == 4, str(body))
    demo_plan = body.get("plan")
    check("全新库演示初始最少清单 = 5（书/了/人/大/天）",
          demo_plan and demo_plan["teach_count"] == 5
          and demo_plan["teach_keys"] == ["书|shū", "了|le", "人|rén", "大|dà", "天|tiān"],
          str(demo_plan and demo_plan["teach_keys"]))
    check("演示方案每篇上限核对通过",
          demo_plan and all(v["cap_met"] for v in demo_plan["lessons"]),
          str(demo_plan and [(v["title"], v["remaining_after"], v["cap"]) for v in demo_plan["lessons"]]))
    demo_html = demo_client.get("/prep").get_data(as_text=True)
    teach_boxes = demo_html.count('class="teach-check"')
    check("演示页含三天跨篇徽章与 5 个默认勾选框",
          "跨 3 篇共用" in demo_html and teach_boxes == 5
          and 'value="天|tiān"' in demo_html,
          f"badge={'跨 3 篇共用' in demo_html} boxes={teach_boxes}")
    # 无 JS 表单路径：只勾选「书」「了」提交
    resp = demo_client.post("/prep/taught", data={"taught": ["书|shū", "了|le"]})
    check("表单勾选保存 302 回推荐锚点", resp.status_code == 302
          and resp.headers["Location"].endswith("/prep#plan-result"),
          f"status={resp.status_code} loc={resp.headers.get('Location')}")
    api_demo = demo_client.get("/api/prep").get_json()
    check("表单保存后重算 -> 新最少清单 3 项 [人/大/天]",
          api_demo.get("plan") and api_demo["plan"]["teach_count"] == 3
          and api_demo["plan"]["teach_keys"] == ["人|rén", "大|dà", "天|tiān"],
          str(api_demo.get("plan") and api_demo["plan"]["teach_keys"]))
    demo_conn = sqlite3.connect(demo_db)
    demo_taught = demo_conn.execute(
        "SELECT COUNT(*) FROM known_pronunciations WHERE source='recommend'"
    ).fetchone()[0]
    demo_conn.close()
    check("表单勾选的书/了已按显示字和音写入演示库（source=recommend）", demo_taught == 2, str(demo_taught))

    # 主库上验证已会项删除接口与首页入口
    known_list = client.get("/api/prep").get_json()["known"]
    ming_row = next((k for k in known_list if k["hanzi"] == "明" and k["pinyin"] == "míng"), None)
    check("已会清单中能找到 T10e 手填的明 míng", ming_row is not None)
    if ming_row:
        resp, body = jpost(f"/prep/known/{ming_row['id']}/delete", {})
        check("删除已会项 200", resp.status_code == 200 and body.get("ok"), str(body))
        known_after_del = client.get("/api/prep").get_json()["known"]
        check("删除后清单不再含明 míng",
              not any(k["hanzi"] == "明" and k["pinyin"] == "míng" for k in known_after_del))
    home_html = client.get("/").get_data(as_text=True)
    check("首页有预习推荐 CTA 与演示入口",
          'href="/prep"' in home_html and "跨课文预习字音推荐" in home_html
          and 'action="/prep/demo"' in home_html)

    # ------------------------------------------------------------ 汇总
    print("\n" + "=" * 60)
    print(f"自测结果：{PASS} 通过 / {FAIL} 失败")
    if FAILURES:
        print("\n失败项：")
        for f in FAILURES:
            print(f"  - {f}")
    print("=" * 60)
    return 1 if FAIL else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        sys.exit(2)
