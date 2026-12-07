"""核心分析引擎。

职责（全部为纯函数，不依赖 Flask / SQLite，方便自测）：

1. 从课文原文中切出「连续汉字段」（标点、空格、字母数字等都会断开段）。
2. 在词表上建立切词图：位置 i -> j 的边代表在该片段使用某个词，
   每条词边携带该词的一组逐字读音。
3. 用正/反向可达 DP 求每个字位在「所有完整读法」中可能出现的拼音集合：
   - 集合只有一个音节 => 所有切词/读音组合在该字位一致，可印；
   - 集合有多个音节 => 读音分歧，标出字位；
   - 存在无法完整覆盖的区间 => 用最大覆盖 DP 找出接不全的片段。
4. 应用老师的人工指定（某处固定用词，可选固定读音），只保留符合全部
   指定的读法宇宙；失效指定（词/读音被删、锚点变化）由路由层解析后
   以 issue 形式进入结果，引擎不把失效选择当作约束。
"""

from __future__ import annotations

import re
from typing import Any

# CJK 扩展 A (U+3400..U+4DBF) + 统一表意 (U+4E00..U+9FFF) + 兼容表意 (U+F900..U+FAFF)
HAN_RE = re.compile(r"[㐀-䶿一-鿿豈-﫿]")

SEG_COUNT_CAP = 100_000


def is_han_char(ch: str) -> bool:
    return bool(ch) and HAN_RE.fullmatch(ch) is not None


def normalize_syllables(value: Any) -> list[str]:
    """把一组逐字读音规范化为非空字符串列表。"""
    if not isinstance(value, list):
        raise ValueError("读音组必须是按字排列的列表")
    out: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError("每个字的读音必须是文本")
        syl = item.strip()
        if not syl:
            raise ValueError("每个字都必须填写读音")
        out.append(syl)
    return out


def reading_matches_word(pinyin: list[str], word_text: str) -> bool:
    return (
        isinstance(pinyin, list)
        and len(pinyin) == len(word_text)
        and all(isinstance(s, str) and s.strip() for s in pinyin)
    )


def han_units(content: str) -> list[dict[str, Any]]:
    """课文中所有汉字，按出现顺序给出全局汉字序号 hi 与原文区间。"""
    content = content or ""
    return [
        {"hi": i, "ch": m.group(), "raw_start": m.start(), "raw_end": m.end()}
        for i, m in enumerate(HAN_RE.finditer(content))
    ]


def build_runs(content: str, units: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """把相邻（原文中首尾相接）的汉字归为一个连续汉字段。"""
    units = units if units is not None else han_units(content)
    runs: list[dict[str, Any]] = []
    for u in units:
        if runs and u["raw_start"] == runs[-1]["raw_end"]:
            r = runs[-1]
            r["chars"].append(u)
            r["raw_end"] = u["raw_end"]
            r["end_hi"] = u["hi"] + 1
        else:
            runs.append(
                {
                    "index": len(runs),
                    "chars": [u],
                    "raw_start": u["raw_start"],
                    "raw_end": u["raw_end"],
                    "start_hi": u["hi"],
                    "end_hi": u["hi"] + 1,
                }
            )
    for r in runs:
        r["text"] = "".join(c["ch"] for c in r["chars"])
    return runs


def _usable_readings(word: dict[str, Any]) -> list[dict[str, Any]]:
    """词下可用于完整读法的读音组（字数必须与词一致）。"""
    text = word.get("text", "")
    out = []
    for rd in word.get("readings", []) or []:
        py = rd.get("pinyin")
        if reading_matches_word(py, text):
            out.append({"id": rd.get("id"), "pinyin": [s.strip() for s in py]})
    return out


def analyze_interval(s: str, word_map: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """分析一个（子）串在词表上的全部完整读法。

    word_map: {词面: {"word": 词dict, "readings": [可用读音...]}}
    """
    length = len(s)

    # 按词长建索引，避免每个位置遍历全部词
    by_len: dict[int, dict[str, dict[str, Any]]] = {}
    for surface, entry in word_map.items():
        if entry["readings"]:
            by_len.setdefault(len(surface), {})[surface] = entry

    edges: list[dict[str, Any]] = []
    edges_from: list[list[dict[str, Any]]] = [[] for _ in range(length + 1)]
    for i in range(length):
        for wlen, surface_map in by_len.items():
            j = i + wlen
            if j > length:
                continue
            entry = surface_map.get(s[i:j])
            if entry is None:
                continue
            for rd in entry["readings"]:
                edge = {"i": i, "j": j, "word": entry["word"], "reading": rd}
                edges.append(edge)
                edges_from[i].append(edge)

    # 正向可达：位置 i 能否从串首完整切到 i
    reach = [False] * (length + 1)
    reach[0] = True
    for i in range(length):
        if reach[i]:
            for e in edges_from[i]:
                reach[e["j"]] = True

    # 反向可达：位置 j 能否切到串尾
    can_end = [False] * (length + 1)
    can_end[length] = True
    for i in range(length - 1, -1, -1):
        for e in edges_from[i]:
            if can_end[e["j"]]:
                can_end[i] = True
                break

    coverable = reach[length]

    # 每个字位在「位于某条完整读法路径上的边」中出现过的全部音节
    candidates: list[set[str]] = [set() for _ in range(length)]
    for e in edges:
        if reach[e["i"]] and can_end[e["j"]]:
            for k, syl in enumerate(e["reading"]["pinyin"]):
                candidates[e["i"] + k].add(syl)

    positions = []
    for k in range(length):
        cs = sorted(candidates[k])
        positions.append(
            {
                "local": k,
                "ch": s[k],
                "candidates": cs,
                "pinyin": cs[0] if len(cs) == 1 else None,
                "disagree": len(cs) > 1,
                "covered": len(cs) > 0,
            }
        )

    # 最大覆盖 DP（允许把无法被词覆盖的单字跳过为缺口），用于定位片段
    dp = [-1] * (length + 1)
    parent: list[tuple | None] = [None] * (length + 1)
    dp[0] = 0
    for i in range(length):
        if dp[i] < 0:
            continue
        for e in edges_from[i]:
            value = dp[i] + (e["j"] - e["i"])
            if value > dp[e["j"]]:
                dp[e["j"]] = value
                parent[e["j"]] = ("word", i, e)
        if dp[i] > dp[i + 1]:
            dp[i + 1] = dp[i]
            parent[i + 1] = ("gap", i, None)

    labels: list[Any] = [None] * length
    cur = length
    while cur > 0 and parent[cur] is not None:
        kind, prev, payload = parent[cur]
        if kind == "gap":
            labels[prev] = "gap"
            cur = prev
        else:
            e = payload
            for k in range(e["i"], e["j"]):
                labels[k] = e
            cur = prev

    gaps: list[dict[str, Any]] = []
    p = 0
    while p < length:
        if labels[p] == "gap":
            q = p + 1
            while q < length and labels[q] == "gap":
                q += 1
            gaps.append({"start": p, "end": q, "text": s[p:q]})
            p = q
        else:
            p += 1

    used_edge_objs: list[dict[str, Any]] = []
    seen_edge_ids: set[int] = set()
    for lab in labels:
        if isinstance(lab, dict) and id(lab) not in seen_edge_ids:
            seen_edge_ids.add(id(lab))
            used_edge_objs.append(lab)
    used_edges = sorted(used_edge_objs, key=lambda e: (e["i"], e["j"]))
    segmentation = [
        {
            "start": e["i"],
            "end": e["j"],
            "word_id": e["word"].get("id"),
            "word": e["word"]["text"],
            "reading_id": e["reading"].get("id"),
            "pinyin": list(e["reading"]["pinyin"]),
            "forced": False,
        }
        for e in used_edges
    ]

    # 切词方式数 / 完整读法数（饱和计数，仅用于界面展示）
    word_edges_from: list[list[tuple[int, Any, int]]] = [[] for _ in range(length + 1)]
    seen_keys: set[tuple] = set()
    for e in edges:
        key = (e["i"], e["j"], e["word"].get("id"))
        if key in seen_keys:
            continue
        seen_keys.add(key)
        word_edges_from[e["i"]].append(
            (e["j"], e["word"].get("id"), len(word_map[e["word"]["text"]]["readings"]))
        )

    seg_count = [0] * (length + 1)
    reading_count = [0] * (length + 1)
    seg_count[0] = 1
    reading_count[0] = 1
    for i in range(length):
        for j, _wid, n_readings in word_edges_from[i]:
            seg_count[j] = min(SEG_COUNT_CAP, seg_count[j] + seg_count[i])
            reading_count[j] = min(
                SEG_COUNT_CAP, reading_count[j] + reading_count[i] * max(1, n_readings)
            )

    return {
        "coverable": coverable,
        "positions": positions,
        "gaps": gaps,
        "segmentation": segmentation,
        "seg_count": seg_count[length],
        "reading_count": reading_count[length],
    }


def analyze(content: str, words: list[dict[str, Any]], selections: list[dict[str, Any]]) -> dict[str, Any]:
    """对整篇课文做分析，返回可直接 JSON 序列化的结果。

    words: [{"id", "text", "readings": [{"id", "pinyin": [..]}]}]
    selections: 路由层解析后的选择，每项含：
        id, han_start, han_end, span_text, word_snapshot, reading_snapshot(list|None),
        word(解析到的词 dict 或 None), reading(解析到的读音 dict 或 None)
    """
    content = content or ""
    units = han_units(content)
    runs = build_runs(content, units)

    word_map: dict[str, dict[str, Any]] = {}
    for w in words:
        word_map[w["text"]] = {"word": w, "readings": _usable_readings(w)}

    blockers: list[dict[str, Any]] = []
    selection_views: list[dict[str, Any]] = []
    valid_constraints: dict[int, list[tuple[int, int, dict[str, Any]]]] = {r["index"]: [] for r in runs}

    # 1) 解析/校验人工指定，失效选择直接成为阻断项并保留在原处
    for s in selections:
        sv = dict(s)
        hs, he = int(s["han_start"]), int(s["han_end"])
        span_snapshot = s.get("span_text") or ""
        if 0 <= hs < he <= len(units):
            slice_now = "".join(u["ch"] for u in units[hs:he])
        else:
            slice_now = ""

        issue_kind = None
        message = None
        if not slice_now or slice_now != span_snapshot:
            issue_kind = "anchor_changed"
            message = (
                f"原指定片段「{span_snapshot or s.get('word_snapshot') or '?'}」"
                "在课文中的位置已对不上（课文可能被编辑过），请在原处重新选择或取消该指定。"
            )
        elif s.get("word") is None:
            issue_kind = "word_deleted"
            shown = s.get("word_snapshot") or span_snapshot
            message = (
                f"已选用词「{shown}」被从词表删除，选择仍保留在「{span_snapshot}」处；"
                "请重新选择用词/读音，或取消这条指定。"
            )
        elif s.get("reading_snapshot") is not None and s.get("reading") is None:
            issue_kind = "reading_deleted"
            snap = s.get("reading_snapshot")
            label = " ".join(snap) if isinstance(snap, list) else str(snap)
            message = (
                f"已选读音组（{label}）被从词表删除，选择仍保留在「{span_snapshot}」处；"
                "请重新选择读音，或取消这条指定。"
            )

        if issue_kind:
            sv["issue_kind"] = issue_kind
            blockers.append(
                {
                    "type": "selection",
                    "kind": issue_kind,
                    "selection_id": s["id"],
                    "han_start": hs,
                    "han_end": he,
                    "fragment": span_snapshot,
                    "message": message,
                }
            )
        else:
            sv["issue_kind"] = None

        selection_views.append(sv)

    # 2) 把有效指定挂到对应汉字段（锚点必须完全落在同一段内）
    for sv in selection_views:
        if sv["issue_kind"] is not None:
            continue
        hs, he = int(sv["han_start"]), int(sv["han_end"])
        target_run = None
        for r in runs:
            if r["start_hi"] <= hs and he <= r["end_hi"]:
                target_run = r
                break
        if target_run is None:
            sv["issue_kind"] = "anchor_changed"
            blockers.append(
                {
                    "type": "selection",
                    "kind": "anchor_changed",
                    "selection_id": sv["id"],
                    "han_start": hs,
                    "han_end": he,
                    "fragment": sv.get("span_text", ""),
                    "message": "指定片段跨过了标点或已不在同一段连续汉字内，请重新选择或取消。",
                }
            )
            continue
        a = hs - target_run["start_hi"]
        b = he - target_run["start_hi"]
        if target_run["text"][a:b] != sv["span_text"]:
            sv["issue_kind"] = "anchor_changed"
            blockers.append(
                {
                    "type": "selection",
                    "kind": "anchor_changed",
                    "selection_id": sv["id"],
                    "han_start": hs,
                    "han_end": he,
                    "fragment": sv.get("span_text", ""),
                    "message": "指定片段的文字与当前课文不一致，请重新选择或取消。",
                }
            )
            continue
        valid_constraints[target_run["index"]].append((a, b, sv))

    # 3) 逐段分析：把强制指定切成 forced 片，其余为自由片分别求全读法
    run_results: list[dict[str, Any]] = []
    hi_info: dict[int, dict[str, Any]] = {}

    for r in runs:
        rtext = r["text"]
        length = len(rtext)
        base = analyze_interval(rtext, word_map)
        constraints = sorted(valid_constraints[r["index"]], key=lambda x: (x[0], x[1]))

        overlap = False
        for k in range(1, len(constraints)):
            if constraints[k][0] < constraints[k - 1][1]:
                overlap = True
        if overlap:
            blockers.append(
                {
                    "type": "selection",
                    "kind": "overlap",
                    "run_index": r["index"],
                    "message": "同一字位上存在互相重叠的人工指定，请取消其中一条。",
                }
            )

        # 切出 pieces
        pieces: list[tuple[str, int, int, dict[str, Any] | None]] = []
        cursor = 0
        for a, b, sv in constraints:
            if a < cursor:  # 重叠/乱序保护
                continue
            if a > cursor:
                pieces.append(("free", cursor, a, None))
            pieces.append(("forced", a, b, sv))
            cursor = b
        if cursor < length:
            pieces.append(("free", cursor, length, None))
        if not pieces:
            pieces.append(("free", 0, length, None))

        positions: list[dict[str, Any] | None] = [None] * length
        gaps: list[dict[str, Any]] = []
        segmentation: list[dict[str, Any]] = []
        run_blocked = overlap

        for kind, lo, hi, sv in pieces:
            if kind == "free":
                res = analyze_interval(rtext[lo:hi], word_map)
                for k, p in enumerate(res["positions"]):
                    gk = lo + k
                    positions[gk] = {
                        "hi": r["start_hi"] + gk,
                        "ch": rtext[gk],
                        "candidates": p["candidates"],
                        "pinyin": p["pinyin"],
                        "disagree": p["disagree"],
                        "missing": len(p["candidates"]) == 0,
                    }
                for g in res["gaps"]:
                    gs, ge = lo + g["start"], lo + g["end"]
                    gaps.append(
                        {
                            "start": gs,
                            "end": ge,
                            "start_hi": r["start_hi"] + gs,
                            "end_hi": r["start_hi"] + ge,
                            "text": rtext[gs:ge],
                            "reason": "coverage",
                        }
                    )
                for e in res["segmentation"]:
                    segmentation.append({**e, "start": e["start"] + lo, "end": e["end"] + lo})
                if not res["coverable"]:
                    run_blocked = True
            else:
                assert sv is not None
                a, b = lo, hi
                w = sv.get("word")
                pinned = sv.get("reading")
                allowed = [pinned] if pinned is not None else (_usable_readings(w) if w else [])
                piece_text = rtext[a:b]
                if w is None or w.get("text") != piece_text or not allowed:
                    run_blocked = True
                    gaps.append(
                        {
                            "start": a,
                            "end": b,
                            "start_hi": r["start_hi"] + a,
                            "end_hi": r["start_hi"] + b,
                            "text": piece_text,
                            "reason": "selection_unusable",
                            "selection_id": sv["id"],
                        }
                    )
                    blockers.append(
                        {
                            "type": "coverage",
                            "run_index": r["index"],
                            "selection_id": sv["id"],
                            "fragment": piece_text,
                            "start_hi": r["start_hi"] + a,
                            "end_hi": r["start_hi"] + b,
                            "message": (
                                f"指定片段「{piece_text}」的用词/读音接不进当前切词，"
                                "请重选或取消该指定。"
                            ),
                        }
                    )
                    for gk in range(a, b):
                        positions[gk] = {
                            "hi": r["start_hi"] + gk,
                            "ch": rtext[gk],
                            "candidates": [],
                            "pinyin": None,
                            "disagree": False,
                            "missing": True,
                        }
                    continue

                cand_sets = [set() for _ in range(b - a)]
                for rd in allowed:
                    for k, syl in enumerate(rd["pinyin"]):
                        cand_sets[k].add(syl)
                for k in range(b - a):
                    cs = sorted(cand_sets[k])
                    positions[a + k] = {
                        "hi": r["start_hi"] + a + k,
                        "ch": rtext[a + k],
                        "candidates": cs,
                        "pinyin": cs[0] if len(cs) == 1 else None,
                        "disagree": len(cs) > 1,
                        "missing": False,
                    }
                chosen = allowed[0]
                segmentation.append(
                    {
                        "start": a,
                        "end": b,
                        "word_id": w.get("id"),
                        "word": w["text"],
                        "reading_id": chosen.get("id"),
                        "pinyin": list(chosen["pinyin"]),
                        "forced": True,
                        "selection_id": sv["id"],
                    }
                )

        for gk, p in enumerate(positions):
            if p is None:
                p = {
                    "hi": r["start_hi"] + gk,
                    "ch": rtext[gk],
                    "candidates": [],
                    "pinyin": None,
                    "disagree": False,
                    "missing": True,
                }
                positions[gk] = p
                run_blocked = True
            p["run_index"] = r["index"]
            hi_info[p["hi"]] = p

        disagree_hi = [p["hi"] for p in positions if p["disagree"]]

        # 接不全片段 -> 阻断项
        for g in gaps:
            if g["reason"] != "coverage":
                continue
            blockers.append(
                {
                    "type": "coverage",
                    "run_index": r["index"],
                    "fragment": g["text"],
                    "start_hi": g["start_hi"],
                    "end_hi": g["end_hi"],
                    "message": (
                        f"第 {r['index'] + 1} 段连续汉字中的片段「{g['text']}」读法接不全："
                        "词表缺少能把它完整覆盖的词（或词还没有逐字读音组）。"
                    ),
                }
            )

        # 读音分歧字位 -> 阻断项（相邻字位合并成一组）
        if disagree_hi:
            groups: list[list[int]] = []
            for hi in disagree_hi:
                if groups and hi == groups[-1][-1] + 1:
                    groups[-1].append(hi)
                else:
                    groups.append([hi])
            for grp in groups:
                details = []
                for hi in grp:
                    p = hi_info[hi]
                    details.append(f"「{p['ch']}」可能读 {' / '.join(p['candidates'])}")
                blockers.append(
                    {
                        "type": "conflict",
                        "run_index": r["index"],
                        "positions": grp,
                        "message": (
                            f"第 {r['index'] + 1} 段存在读音分歧字位："
                            + "；".join(details)
                            + "。所有完整读法的逐字拼音不一致，请指定用词/读音或补全词表。"
                        ),
                    }
                )

        if gaps:
            status = "coverage"
        elif disagree_hi:
            status = "disagreement"
        elif run_blocked:
            status = "coverage"
        else:
            status = "ok"

        run_results.append(
            {
                "index": r["index"],
                "text": rtext,
                "start_hi": r["start_hi"],
                "end_hi": r["end_hi"],
                "raw_start": r["raw_start"],
                "raw_end": r["raw_end"],
                "status": status,
                "positions": positions,
                "gaps": gaps,
                "disagree_hi": disagree_hi,
                "segmentation": sorted(segmentation, key=lambda e: (e["start"], e["end"])),
                "seg_count": base["seg_count"],
                "reading_count": base["reading_count"],
            }
        )

    return {
        "printable": len(blockers) == 0,
        "blockers": blockers,
        "runs": run_results,
        "hi_info": hi_info,
        "selections": selection_views,
        "han_count": len(units),
        "run_count": len(runs),
    }


def build_tokens(content: str, analysis: dict[str, Any]) -> list[dict[str, Any]]:
    """把原文逐字符转成模板 token：汉字带分析结果，其余原样保留。"""
    units = han_units(content or "")
    raw_start_to_hi = {u["raw_start"]: u["hi"] for u in units}
    tokens: list[dict[str, Any]] = []
    for idx, ch in enumerate(content or ""):
        hi = raw_start_to_hi.get(idx)
        if hi is None:
            tokens.append({"kind": "text", "ch": ch})
        else:
            tokens.append({"kind": "han", "ch": ch, "hi": hi, "info": analysis["hi_info"].get(hi, {})})
    return tokens
