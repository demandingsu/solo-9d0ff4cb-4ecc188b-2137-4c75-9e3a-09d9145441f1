"""预习字音推荐（跨课文的最少预教清单）。

老师在工作台选最多 6 篇已完成校音的自读课文，填入本班已经会读的
（字, 音），并给每篇设一个「陌生字音种类上限」。本模块负责：

1. 解析老师手填的已会字音文本（每行一个「字 音节」）；
2. 从课文分析引擎的校定结果中提取每篇的 (字, 读音) 类型；
3. 按约定计数：
   - 同一篇内 (字, 音) 相同只算一次（重复出现不重复计）；
   - 同一个 (字, 音) 教一次，对所有选中课文同时生效（跨篇共用）；
   - 同字异音（如 长 cháng 与 长 zhǎng）是两个不同条目，分开算；
4. 精确求解「最少要提前教哪些字音」：选最少的全局条目，使每篇在
   预教后剩余的陌生种类数都不超过该篇上限。

求解器是记忆化 DFS 精确 DP（不是贪心近似），并在等优解中返回按
(字, 拼音) 字典序最小的一组，保证清单稳定、可复现、可自测。

本模块全部为纯函数 / 纯数据结构，不依赖 Flask 与 SQLite，方便单测。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Iterable

from .engine import is_han_char

#: 一次最多选择的课文篇数
MAX_PREP_LESSONS = 6
#: 选中范围内合计支持的陌生（字,音）种类上限
MAX_UNFAMILIAR_KINDS = 36
#: 每篇陌生字音上限的默认值（老师可改）
DEFAULT_CAP = 3
#: 每篇上限允许填写的最大值
MAX_CAP = 36

# 每行：一个汉字 + 一个音节；分隔符可以是空白、逗号、顿号、分号、等号、冒号，
# 也可以直接连写（长zhǎng）。音节本身不含空白/分隔符。
_KNOWN_LINE_RE = re.compile(
    r"^\s*(["
    r"㐀-䶿"
    r"一-鿿"
    r"豈-﫿"
    r"])\s*[\s,，、;；=:：]*([^\s,，、;；=:：]+?)\s*$"
)


class PrepError(Exception):
    """推荐流程的可预期错误；status/code 供路由区分表单与 JSON 响应。"""

    def __init__(
        self,
        message: str,
        *,
        code: str = "prep_error",
        status: int = 400,
        payload: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.payload = payload or {}


# ---------------------------------------------------------------- 已会字音解析

def normalize_known_items(items: Any) -> list[tuple[str, str]]:
    """把 JSON/表单传来的结构化已会项规范化为去重后的 (字, 音) 列表。

    接受：[{"hanzi": "长", "pinyin": "zhǎng"}]、[{"ch":..,"pinyin":..}]、
    [["长", "zhǎng"]]、[("长", "zhǎng")]。
    """
    if items is None:
        return []
    if isinstance(items, str):
        pairs, errors = parse_known_text(items)
        if errors:
            raise PrepError("已会字音有误：" + "；".join(errors[:5]))
        return pairs
    if not isinstance(items, (list, tuple)):
        raise PrepError("已会字音数据格式不正确")

    out: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for idx, item in enumerate(items, start=1):
        ch = py = None
        if isinstance(item, dict):
            ch = item.get("hanzi") or item.get("ch") or item.get("char")
            py = item.get("pinyin") or item.get("py") or item.get("reading")
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            ch, py = item[0], item[1]
        if not isinstance(ch, str) or not isinstance(py, str):
            raise PrepError(f"第 {idx} 个已会项缺少字或读音")
        ch = ch.strip()
        py = py.strip()
        if not is_han_char(ch):
            raise PrepError(f"第 {idx} 个已会项的「{ch}」不是单个汉字（每条只填一个字）")
        if not py or any(c.isspace() for c in py):
            raise PrepError(f"「{ch}」的读音必须是单个音节文本")
        key = (ch, py)
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def parse_known_text(text: str) -> tuple[list[tuple[str, str]], list[str]]:
    """解析批量已会字音文本。

    每行格式：``字 音节``，例如 ``长 zhǎng``、``天,tiān``、``了=le``。
    空行与 ``#`` 开头的注释行跳过。返回 (去重保序的条目, 错误信息列表)。
    """
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    errors: list[str] = []
    for lineno, raw in enumerate((text or "").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = _KNOWN_LINE_RE.match(line)
        if not m:
            errors.append(
                f"第 {lineno} 行「{line}」格式无法识别：每行写一个字和它的读音，"
                "如「长 zhǎng」"
            )
            continue
        ch, py = m.group(1), m.group(2).strip()
        if not py:
            errors.append(f"第 {lineno} 行「{line}」缺少读音")
            continue
        # 拼音音节由字母/声调符号/数字组成；若“读音”整段仍是汉字，
        # 说明这行多半是两个字漏了分隔（如「坏行」），按格式错误提示。
        if all(is_han_char(c) for c in py):
            errors.append(
                f"第 {lineno} 行「{line}」的读音不能是汉字：每行只写一个字加它的拼音"
                "（如「坏 huài」），两个字之间请用空格/逗号分开"
            )
            continue
        key = (ch, py)
        if key not in seen:
            seen.add(key)
            pairs.append(key)
    return pairs, errors


def encode_key(ch: str, pinyin: str) -> str:
    """清单条目的稳定表单/JSON 键（字与音按清单显示原样拼接）。"""
    return f"{ch}|{pinyin}"


def decode_key(key: str) -> tuple[str, str]:
    """解析 encode_key 生成的键；失败抛 PrepError。"""
    if not isinstance(key, str) or "|" not in key:
        raise PrepError(f"清单条目键无效：{key!r}")
    ch, py = key.split("|", 1)
    ch, py = ch.strip(), py.strip()
    if not is_han_char(ch) or not py:
        raise PrepError(f"清单条目键无效：{key!r}")
    return ch, py


# ---------------------------------------------------------------- 校定读音提取

def calibration_status(analysis: dict[str, Any]) -> tuple[bool, list[str]]:
    """判断一篇课文的校音是否已全部完成，返回 (是否通过, 问题说明列表)。"""
    reasons: list[str] = []
    for b in analysis.get("blockers") or []:
        msg = b.get("message") or b.get("kind") or b.get("type") or "校音问题"
        if msg not in reasons:
            reasons.append(str(msg))
    for p in (analysis.get("hi_info") or {}).values():
        if p is not None and (not p.get("pinyin") or p.get("disagree") or p.get("missing")):
            if not reasons:
                reasons.append("仍有字位读音未校定（分歧或接不全）")
            break
    ok = bool(analysis.get("printable")) and not reasons
    return ok, reasons


def calibrated_pairs(analysis: dict[str, Any]) -> list[tuple[str, str]]:
    """按字位出现顺序提取校定的 (字, 拼音) 类型，同字同音在篇内只保留一次。"""
    hi_info = analysis.get("hi_info") or {}
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for hi in sorted(hi_info, key=lambda x: int(x)):
        info = hi_info[hi] or {}
        ch = info.get("ch")
        py = info.get("pinyin")
        if isinstance(ch, str) and isinstance(py, str) and py.strip():
            key = (ch, py.strip())
            if key not in seen:
                seen.add(key)
                pairs.append(key)
    return pairs


# ---------------------------------------------------------------- 最少预教求解

def solve_min_teach(
    memberships: list[tuple[int, ...] | list[int]],
    needs: list[int],
) -> list[int] | None:
    """精确求最少选择的条目下标。

    memberships[i]：条目 i 出现在哪些篇（篇下标）；每个条目对每篇至多
    贡献 1 个名额（篇内同字同音已去重）。
    needs[l]：第 l 篇至少要选多少个属于它的条目（= max(0, 陌生种类 - 上限)）。

    返回选中条目在 memberships 中的下标列表（按传入顺序，即键排序顺序）；
    若问题不可行返回 None（正常装配下不会发生：把全部陌生条目都教掉必然满足）。
    等优解返回按条目顺序（调用方按 (字,音) 排序传入）字典序最小的一组。
    """
    n = len(memberships)
    m = len(needs)
    if m == 0:
        return []
    if any(need < 0 for need in needs):
        raise ValueError("needs 不能为负")
    if n == 0:
        return [] if all(need == 0 for need in needs) else None

    mem_sets = [set(ms) for ms in memberships]

    # avail[i][l]：下标 >= i 的条目中，属于第 l 篇的还有多少个
    avail = [[0] * m for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for l in range(m):
            avail[i][l] = avail[i + 1][l]
        for l in memberships[i]:
            if 0 <= l < m:
                avail[i][l] += 1

    inf = 10**9

    @lru_cache(maxsize=None)
    def dp(i: int, rem: tuple[int, ...]) -> int:
        for l in range(m):
            if rem[l] > avail[i][l]:  # 剩余条目已无法补齐该篇名额
                return inf
        if i == n:
            return 0 if all(r == 0 for r in rem) else inf
        # 不选条目 i
        best = dp(i + 1, rem)
        # 选条目 i（它对所有所属篇各抵消 1 个待补名额）
        new_rem = tuple(
            max(0, rem[l] - 1) if l in mem_sets[i] else rem[l] for l in range(m)
        )
        take = 1 + dp(i + 1, new_rem)
        if take < best:
            best = take
        return best

    initial = tuple(needs)
    if dp(0, initial) >= inf:
        return None

    # 回溯：在每个下标处，若「选」能达到当前最优代价则优先选
    # （条目已按 (字,音) 排序，优先选最早的键 => 等优解中字典序最小）。
    chosen: list[int] = []
    rem = initial
    for i in range(n):
        skip_cost = dp(i + 1, rem)
        new_rem = tuple(
            max(0, rem[l] - 1) if l in mem_sets[i] else rem[l] for l in range(m)
        )
        take_cost = 1 + dp(i + 1, new_rem)
        current_best = dp(i, rem)
        if take_cost == current_best and take_cost <= skip_cost:
            chosen.append(i)
            rem = new_rem
    return chosen


# ---------------------------------------------------------------- 推荐视图装配

@dataclass
class PrepLessonInput:
    id: int
    title: str
    cap: int
    analysis: dict[str, Any]


def build_prep_plan(
    lessons: list[PrepLessonInput],
    known: Iterable[tuple[str, str]],
) -> dict[str, Any]:
    """根据已装载的课文分析与已会集合，构造完整推荐视图（可直接 JSON 序列化）。

    有课文未完成校音 -> 抛 PrepError(code='calibration_blocked', 409)，
    payload 带课名与问题；陌生合计超过 36 -> 抛 capacity_exceeded。
    """
    if not (1 <= len(lessons) <= MAX_PREP_LESSONS):
        raise PrepError(
            f"一次最多选择 {MAX_PREP_LESSONS} 篇课文（当前 {len(lessons)} 篇）",
            code="too_many_lessons",
            status=400,
        )
    for L in lessons:
        if not isinstance(L.cap, int) or not (0 <= L.cap <= MAX_CAP):
            raise PrepError(
                f"课文「{L.title}」的陌生字音上限必须是 0–{MAX_CAP} 之间的整数",
                code="bad_cap",
                status=400,
            )

    known_set = set(known)

    # 1) 校音闸门：任一篇还有校音问题，指出课名并暂停推荐
    blocked: list[dict[str, Any]] = []
    for L in lessons:
        ok, reasons = calibration_status(L.analysis)
        if not ok:
            blocked.append(
                {
                    "id": L.id,
                    "title": L.title,
                    "reasons": reasons[:6],
                    "blocker_count": len(L.analysis.get("blockers") or []),
                }
            )
    if blocked:
        names = "、".join(f"《{b['title']}》" for b in blocked)
        raise PrepError(
            f"所选课文中 {names} 还有校音问题，已暂停推荐；请先在课文工作台处理读音分歧/"
            "覆盖缺口/失效指定后再生成。已经记下的已会字音仍然保留。",
            code="calibration_blocked",
            status=409,
            payload={"blocked_lessons": blocked},
        )

    # 2) 每篇的校定类型与陌生类型（篇内去重）
    lesson_rows: list[dict[str, Any]] = []
    item_lessons: dict[tuple[str, str], set[int]] = {}
    for li, L in enumerate(lessons):
        pairs = calibrated_pairs(L.analysis)
        unfamiliar = [p for p in pairs if p not in known_set]
        for p in unfamiliar:
            item_lessons.setdefault(p, set()).add(li)
        lesson_rows.append(
            {
                "id": L.id,
                "title": L.title,
                "cap": L.cap,
                "pair_count": len(pairs),
                "unfamiliar": unfamiliar,
            }
        )

    all_keys = sorted(item_lessons.keys(), key=lambda p: (p[0], p[1]))
    total_kinds = len(all_keys)
    if total_kinds > MAX_UNFAMILIAR_KINDS:
        raise PrepError(
            f"所选课文合计有 {total_kinds} 种陌生字音，超过本工作台最多支持的 "
            f"{MAX_UNFAMILIAR_KINDS} 种；请先在「本班已会字音」中补填，或减少所选课文。",
            code="capacity_exceeded",
            status=400,
            payload={"unfamiliar_count": total_kinds, "limit": MAX_UNFAMILIAR_KINDS},
        )

    # 3) 装配求解输入
    memberships = [tuple(sorted(item_lessons[k])) for k in all_keys]
    needs = [max(0, len(row["unfamiliar"]) - row["cap"]) for row in lesson_rows]
    chosen_idx = solve_min_teach(memberships, needs)
    if chosen_idx is None:  # 理论不可达：全教必然满足
        raise PrepError("推荐求解失败：约束无解，请检查每篇上限设置", code="infeasible")
    chosen_set = set(chosen_idx)

    # 4) 组装条目视图
    items: list[dict[str, Any]] = []
    for i, key_pair in enumerate(all_keys):
        ch, py = key_pair
        lidx_list = sorted(item_lessons[key_pair])
        items.append(
            {
                "key": encode_key(ch, py),
                "ch": ch,
                "pinyin": py,
                "lessons": [lessons[li].id for li in lidx_list],
                "lesson_titles": [lessons[li].title for li in lidx_list],
                "lesson_tags": [
                    {"id": lessons[li].id, "title": lessons[li].title} for li in lidx_list
                ],
                "shared": len(lidx_list) > 1,
                "chosen": i in chosen_set,
            }
        )

    # 5) 每篇预教前后计数
    teach_count_in_lesson = [0] * len(lessons)
    for i in chosen_idx:
        for li in memberships[i]:
            teach_count_in_lesson[li] += 1

    lesson_views: list[dict[str, Any]] = []
    for li, row in enumerate(lesson_rows):
        before = len(row["unfamiliar"])
        taught_here = teach_count_in_lesson[li]
        after = before - taught_here
        lesson_views.append(
            {
                "id": row["id"],
                "title": row["title"],
                "cap": row["cap"],
                "pair_count": row["pair_count"],
                "unfamiliar_count": before,
                "required_teach": needs[li],
                "taught_in_plan": taught_here,
                "remaining_after": after,
                "cap_met": after <= row["cap"],
            }
        )

    teach_items = [items[i] for i in chosen_idx]
    return {
        "ok": True,
        "max_lessons": MAX_PREP_LESSONS,
        "max_kinds": MAX_UNFAMILIAR_KINDS,
        "lesson_count": len(lessons),
        "known_count": len(known_set),
        "unfamiliar_total": total_kinds,
        "teach_count": len(teach_items),
        "teach_keys": [it["key"] for it in teach_items],
        "items": items,
        "teach_items": teach_items,
        "lessons": lesson_views,
        "all_caps_met": all(v["cap_met"] for v in lesson_views),
    }


def parse_caps(raw_caps: Any, text_ids: list[int], form: dict | None = None) -> dict[int, int]:
    """从 JSON caps 对象或表单 cap_<id> 字段解析每篇上限；缺省用 DEFAULT_CAP。"""
    caps: dict[int, int] = {}
    raw_map: dict[str, Any] = {}
    if isinstance(raw_caps, dict):
        raw_map = {str(k): v for k, v in raw_caps.items()}
    if form is not None:
        for tid in text_ids:
            val = form.get(f"cap_{tid}")
            if val is not None and str(val).strip() != "":
                raw_map[str(tid)] = val
    for tid in text_ids:
        raw = raw_map.get(str(tid), DEFAULT_CAP)
        try:
            cap = int(str(raw).strip())
        except (TypeError, ValueError) as exc:
            raise PrepError(
                f"课文 ID {tid} 的陌生字音上限必须是整数（收到 {raw!r}）", code="bad_cap"
            ) from exc
        if not (0 <= cap <= MAX_CAP):
            raise PrepError(
                f"每篇陌生字音上限必须在 0–{MAX_CAP} 之间（课文 ID {tid} 收到 {cap}）",
                code="bad_cap",
            )
        caps[tid] = cap
    return caps


def parse_text_ids(raw: Any, form: dict | None = None) -> list[int]:
    """解析选择的课文 ID 列表（JSON 数组 / 逗号串 / 表单多值），去重保序并限 6 篇。"""
    values: list[Any] = []
    if isinstance(raw, (list, tuple)):
        values.extend(raw)
    elif isinstance(raw, str) and raw.strip():
        values.extend(re.split(r"[\s,，、;；]+", raw.strip()))
    if form is not None:
        # 表单多值由调用方用 getlist 传入更稳妥；这里兼容 dict 里的单值
        pass
    if not values and form is not None:
        val = form.get("text_ids")
        if isinstance(val, (list, tuple)):
            values.extend(val)
        elif val:
            values.extend(re.split(r"[\s,，、;；]+", str(val)))

    ids: list[int] = []
    seen: set[int] = set()
    for v in values:
        if v is None or str(v).strip() == "":
            continue
        try:
            tid = int(str(v).strip())
        except (TypeError, ValueError) as exc:
            raise PrepError(f"选择的课文 ID 无效：{v!r}", code="bad_selection") from exc
        if tid not in seen:
            seen.add(tid)
            ids.append(tid)
    if not ids:
        raise PrepError("请至少选择一篇自读课文", code="no_selection")
    if len(ids) > MAX_PREP_LESSONS:
        raise PrepError(
            f"最多选择 {MAX_PREP_LESSONS} 篇自读课文，当前选了 {len(ids)} 篇",
            code="too_many_lessons",
        )
    return ids
