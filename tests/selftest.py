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

运行：
  PYTHONPATH=/workspace:<flask-site> python3 tests/selftest.py
"""

from __future__ import annotations

import json
import os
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
