#!/usr/bin/env python3
"""预习推荐工作台 · 命令行演示驱动（仅用 Python 标准库）。

对一个已经启动的服务（本地 `python3 run.py`、gunicorn 或 `docker compose up`）
自动走一遍任务要求的完整闭环，并打印可读记录：

  1. 健康检查；
  2. 一键载入预置演示方案（4 篇跨篇共用课文 + 示例已会字音 + 每篇上限）；
  3. 打印精确求解出的最少预教清单与每篇上限核对；
  4. 模拟老师勾选全部实际教过的项 -> POST /prep/taught 按显示的字和音
     写入 SQLite 已会清单 -> 服务端用各篇当前读音重算（预期 0 项）；
  5. 再建一节有读音分歧的课文，验证「校音问题 -> 指出课名并暂停推荐」，
     且已记字音不受影响。

用法：
  python3 scripts/demo_prep.py [BASE_URL]
默认 BASE_URL=http://127.0.0.1:8000
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request


def call(base: str, method: str, path: str, payload=None, expect: int | None = None):
    url = base.rstrip("/") + path
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            status = resp.status
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        status = exc.code
    try:
        body = json.loads(raw) if raw else None
    except json.JSONDecodeError:
        body = {"_raw": raw[:500]}
    if expect is not None and status != expect:
        print(f"  !! {method} {path} 期望 HTTP {expect}，实际 {status}：{body}")
    return status, body


def wait_health(base: str, tries: int = 30) -> None:
    for i in range(tries):
        try:
            with urllib.request.urlopen(base.rstrip("/") + "/healthz", timeout=3) as resp:
                if resp.status == 200:
                    print(f"[1] 健康检查通过：{base}/healthz -> {resp.status}")
                    return
        except Exception:  # noqa: BLE001
            time.sleep(1)
    raise SystemExit(f"服务在 {tries}s 内未就绪：{base}")


def print_plan(title: str, plan: dict) -> None:
    print(f"\n--- {title} ---")
    print(
        f"课文 {plan['lesson_count']} 篇 · 合计陌生 {plan['unfamiliar_total']} 种 · "
        f"已会 {plan['known_count']} 个 · 最少预教 {plan['teach_count']} 个"
    )
    print("每篇核对：")
    for v in plan["lessons"]:
        flag = "OK " if v["cap_met"] else "OVER"
        print(
            f"  [{flag}] {v['title']:<12} 校定{v['pair_count']:>2}种 "
            f"陌生{v['unfamiliar_count']:>2} 上限{v['cap']:>2} "
            f"清单覆盖{v['taught_in_plan']} 预教后剩{v['remaining_after']}"
        )
    if plan["teach_items"]:
        print("最少预教清单（按字、音排序的最优解）：")
        for it in plan["teach_items"]:
            sharing = f"  ← 跨 {len(it['lesson_tags'])} 篇：" + "、".join(
                t["title"] for t in it["lesson_tags"]
            ) if it["shared"] else ""
            print(f"  □ {it['ch']} {it['pinyin']}{sharing}")
    else:
        print("  （无需额外预教：每篇剩余陌生都已不超上限）")


def main(argv: list[str]) -> int:
    base = argv[1] if len(argv) > 1 else "http://127.0.0.1:8000"
    wait_health(base)

    print("\n[2] 一键载入预习演示方案 POST /prep/demo")
    status, body = call(base, "POST", "/prep/demo", {})
    if status != 200 or not body.get("ok"):
        print("演示方案载入失败：", status, body)
        return 1
    ids = body["text_ids"]
    print(f"    已创建课文 ID：{ids}；配置上限：{body['caps']}；示例已会 {body['known_added']} 个")
    print_plan("初始推荐（全新演示数据）", body["plan"])
    assert body["plan"]["teach_count"] == 5, "演示初始清单应为 5 项"
    assert body["plan"]["teach_keys"] == ["书|shū", "了|le", "人|rén", "大|dà", "天|tiān"]

    print("\n[3] 模拟老师勾选全部 5 项实际教过 -> POST /prep/taught")
    items = [{"ch": it["ch"], "pinyin": it["pinyin"]} for it in body["plan"]["teach_items"]]
    labels = [f"{i['ch']} {i['pinyin']}" for i in items]
    status, taught = call(base, "POST", "/prep/taught", {"items": items})
    if status != 200 or not taught.get("ok"):
        print("勾选保存失败：", status, taught)
        return 1
    print(f"    已按显示的字和音写入 SQLite：{labels}")
    print_plan("保存后用各篇当前读音重算", taught["plan"])
    assert taught["plan"]["teach_count"] == 0, "全部教过后应无需再教"

    print("\n[4] 校验「校音问题暂停推荐」：新建有读音分歧的《分歧课》")
    status, created = call(base, "POST", "/texts/create", {"title": "分歧演示课", "content": "长大"})
    bad_id = created["id"]
    call(base, "POST", f"/texts/{bad_id}/words",
         {"word": "长", "readings": [["cháng"], ["zhǎng"]]})
    call(base, "POST", f"/texts/{bad_id}/words", {"word": "大", "readings": [["dà"]]})
    status, blocked = call(
        base, "POST", "/prep/plan",
        {"text_ids": ids[:2] + [bad_id],
         "caps": {str(ids[0]): 1, str(ids[1]): 1, str(bad_id): 3}},
        expect=409,
    )
    print(f"    推荐接口 HTTP {status} code={blocked.get('code')}")
    for b in blocked.get("blocked_lessons", []):
        print(f"    ⚠ 暂停并指出课名：《{b['title']}》（{b['blocker_count']} 个校音问题）")
    assert status == 409 and blocked.get("code") == "calibration_blocked"
    assert any(b["id"] == bad_id for b in blocked.get("blocked_lessons", []))

    status, state = call(base, "GET", "/api/prep")
    known_n = len(state.get("known") or [])
    print(f"\n[5] 暂停后 GET /api/prep：SQLite 已会清单仍有 {known_n} 条（已记字音照留）")
    assert known_n >= 16  # 11 个演示手填 + 5 个勾选

    print("\n演示闭环完成：跨篇共用最少解 -> 勾选入库 -> 改/存后重算 -> 校音问题暂停并点名。")
    print(f"工作台页面：{base}/prep")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
