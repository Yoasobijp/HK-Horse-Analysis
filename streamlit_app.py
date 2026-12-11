# -*- coding: utf-8 -*-
"""香港賽馬大彩池聰明投注系統 — Streamlit 介面

執行方式（專案目錄下）：
    .venv/bin/streamlit run app.py
或
    pip install -r requirements.txt
    streamlit run app.py

核心計算在 smartbet.py（不依賴 Streamlit，可用 test_smartbet.py 獨立驗證）。
"""
import csv
import io
import itertools
import json

import streamlit as st

from smartbet import (
    BOOK_TRIPLE_T_P319,
    LEG_NAMES,
    SIXUP_LEG_NAMES,
    book_example_sixup_1a3b_2a,
    book_example_sixup_1a3b_3a,
    book_example_sixup_9_3,
    book_example_sixup_9_3b,
    book_example_triple_1a,
    book_example_triple_2a,
    book_example_triple_t_pad,
    enumerate_sixup_bets,
    enumerate_triple_bets,
    parse_horses,
    solve_six_up,
    solve_triple_t,
    solve_triple_trio,
    trio_counts_by_k,
    validate_legs,
)

st.set_page_config(page_title="大彩池聰明投注系統", page_icon="🐎", layout="wide")

try:
    import scipy  # noqa: F401
except ImportError:
    st.warning("未安裝 scipy：三寶仍可用 DP 精確求解，但六環彩只能用貪心近似解（未必最低）。"
               "請在專案目錄執行 `.venv/bin/pip install -r requirements.txt` 再重開程式。")

PRESETS = {
    "自訂": None,
    "書例：三寶 2A5B／2A4B／1A3B，買 1A（108注 $540）": ("triple", book_example_triple_1a),
    "書例：三寶 每關 2A5B，買 2A（68注 $340）": ("triple", book_example_triple_2a),
    "書例：三寶 每關 1A4B，買 1A（61注 $310）": (
        "triple", lambda: ([[1], [1], [1]], [[2, 3, 4, 5]] * 3, 1)),
    "示範：三T 1A3B／1A3B／2A2B，買 1A（加注 36注$360 → 64注$128）": (
        "triple_t", book_example_triple_t_pad),
    "書例：六環彩 9.3（B 2,3,4,5,6,7，買≥3A，理論 $3,976）": (
        "sixup", book_example_sixup_9_3),
    "書例：六環彩 B 2,2,3,3,4,4，買≥3A（書中 $2,252）": (
        "sixup", book_example_sixup_9_3b),
    "書例：六環彩 每關 1A3B，買≥3A（理論 694 注）": (
        "sixup", book_example_sixup_1a3b_3a),
    "書例：六環彩 每關 1A3B，買≥2A（1909 注 $3,818）": (
        "sixup", book_example_sixup_1a3b_2a),
}


def _fmt_horses(nums):
    return ",".join(map(str, nums))


def _apply_preset(name):
    preset = PRESETS.get(name)
    if not preset:
        return
    kind, fn = preset
    a, b, min_a = fn()
    if kind == "sixup":
        st.session_state["bet_kind"] = "六環彩 Six Up"
        st.session_state["min_a6"] = min_a
        for i in range(6):
            st.session_state[f"sa{i}"] = _fmt_horses(a[i])
            st.session_state[f"sb{i}"] = _fmt_horses(b[i])
        return
    st.session_state["bet_kind"] = "三寶 Triple Trio" if kind == "triple" else "三T Triple T"
    st.session_state["min_a"] = min_a
    for i in range(3):
        st.session_state[f"a{i}"] = _fmt_horses(a[i])
        st.session_state[f"b{i}"] = _fmt_horses(b[i])


def _apply_preset_from_state():
    """供「載入所選例子」按鈕的 on_click 回呼：在 widget 建立前改 session_state 才合法。"""
    _apply_preset(st.session_state.get("preset", "自訂"))


# ---------------------------------------------------------------------------
# 標題與概念說明
# ---------------------------------------------------------------------------
st.title("🐎 香港賽馬大彩池聰明投注系統")
st.caption("依據《計得精彩》第九章「大彩池的投注策略」的馬膽式投注概念設計")

with st.expander("📖 馬膽式投注概念與門檻（按此展開）", expanded=False):
    st.markdown(
        """
**A 馬 / B 馬**：每關把心水馬分為兩類——A 馬是馬膽（較有信心），B 馬是邊線馬。
買三寶時，你要決定「起碼有幾關由 A 馬勝出才收錢」：**買 1A**（至少一關 A 馬勝出）
或 **買 2A**（至少兩關 A 馬勝出）。不買 0A（BBB，全是邊線馬勝出），因為那不算是你的真正心水。

**門檻（書中寫明的是注數門檻）**：
- 三寶：每張彩票滿 **20 注**可買 **$5** 一注，否則 **$10** 一注。
- 三T：每張彩票滿 **50 注**可買 **$2** 一注（書 p.318-319）。
- 六環彩：每注金額分五級——滿 50 注 **$2**、34–49 注 **$3**、25–33 注 **$4**、
  20–24 注 **$5**、不足 20 注 **$10**（書 p.301、p.304 的例子數字；
  與「每張彩票總額須達 $100」的推斷規則吻合，書中未明文寫出 $100 規則）。
- 20注×$5 = 50注×$2 = $100，這個 $100 只是推算出來的每張最低總額，書中並無明文寫出 $100 規則。

**六環彩的目標是六寶獎**：六環彩派彩 50% 給六寶獎、50% 給正獎（書 p.299），
正獎只是安慰獎。書中提醒：就算每關有 1/2 機會選中頭馬，中六寶獎的機會亦只有 1/64；
若以二十萬元作六環彩基金，每次只可用 $2,000–$4,000 投注，留待有多寶時才出擊（p.310）。

**理論下限 vs 實際最低可行金額**：
- **理論下限** = 需要覆蓋的總注數 × 最低單位（假設每一注都能用最低單位買）。
- **實際最低可行金額** = 考慮「每張彩票注數不足就要用高單位」後，真正能買到的最便宜總額。
- 兩者差距來自小注數彩票被迫用 $10 一注；聰明買法就是把小組合併進大彩票，湊夠注數用低單位買。

**三T 的 $10 對比**：書中三T一節只提 $2／50注門檻，未提 $10；本程式「不足 50 注時以 $10 一注計」是**用戶指定**的設計（類比三寶不足注數時的單位），並非書中寫法。
"""
    )

# ---------------------------------------------------------------------------
# 投注種類與例子
# ---------------------------------------------------------------------------
col_kind, col_preset = st.columns([1, 2])
with col_kind:
    bet_kind = st.radio(
        "投注種類",
        ["三寶 Triple Trio", "三T Triple T", "六環彩 Six Up"],
        key="bet_kind",
        help="三寶：三關頭馬互串；三T：三關三甲（Trio）互串；六環彩：六關頭馬互串。",
    )
with col_preset:
    preset_name = st.selectbox("載入例子", list(PRESETS.keys()), key="preset")
    st.button("載入所選例子", on_click=_apply_preset_from_state)

is_triple = bet_kind.startswith("三寶")
is_triple_t = bet_kind.startswith("三T")
is_sixup = bet_kind.startswith("六環彩")
if is_sixup:
    min_a = st.selectbox(
        "買幾 A（起碼有幾關 A 馬勝出）",
        [1, 2, 3, 4, 5, 6],
        index=2,
        key="min_a6",
        format_func=lambda v: f"買 {v}A",
        help="書中主例為買 3A；2A、4A 為集團常用（p.310）。",
    )
else:
    min_a_label = "買幾 A（起碼有幾關 A 馬勝出）" if is_triple else "每關三甲至少幾匹 A 馬"
    min_a = st.radio(
        min_a_label,
        [1, 2],
        key="min_a",
        format_func=lambda v: f"買 {v}A" if is_triple else f"至少 {v} 匹 A 馬",
        horizontal=True,
    )

# ---------------------------------------------------------------------------
# 每關 A / B 輸入
# ---------------------------------------------------------------------------
st.subheader("每關輸入 A 馬（馬膽）與 B 馬（邊線）")
st.caption("馬號以逗號分隔，如 1,2；每關 A 馬與 B 馬不可重疊。三T 每關合共至少 3 匹。")


def _leg_inputs(idx, leg_name, key_prefix):
    a_txt = st.text_input(f"{leg_name} A 馬", key=f"{key_prefix}a{idx}",
                          placeholder="例如 1,2")
    b_txt = st.text_input(f"{leg_name} B 馬", key=f"{key_prefix}b{idx}",
                          placeholder="例如 3,4,5,6,7")
    try:
        return parse_horses(a_txt), parse_horses(b_txt)
    except ValueError as e:
        st.error(str(e))
        return [], []


a_legs, b_legs = [], []
if is_sixup:
    for row in range(2):
        cols = st.columns(3)
        for j in range(3):
            i = row * 3 + j
            with cols[j]:
                st.markdown(f"**{SIXUP_LEG_NAMES[i]}**")
                a, b = _leg_inputs(i, SIXUP_LEG_NAMES[i], "s")
                a_legs.append(a)
                b_legs.append(b)
else:
    cols = st.columns(3)
    for i in range(3):
        with cols[i]:
            st.markdown(f"**{LEG_NAMES[i]}**")
            a, b = _leg_inputs(i, LEG_NAMES[i], "")
            a_legs.append(a)
            b_legs.append(b)

calc = st.button("🧮 計算最便宜買法", type="primary", width="stretch")


def _tickets_csv(rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["彩票", "頭關", "次關", "尾關", "覆蓋組合", "注數", "每注金額(HK$)", "彩票金額(HK$)"])
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


def _json_bytes(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")


# ---------------------------------------------------------------------------
# 三寶結果
# ---------------------------------------------------------------------------
if calc and is_triple:
    try:
        validate_legs(a_legs, b_legs, min_total_per_leg=1)
        r = solve_triple_trio(a_legs, b_legs, min_a)
    except ValueError as e:
        st.error(str(e))
        st.stop()

    for w in r.warnings:
        st.warning(w)
    st.subheader(f"結果：三寶，買 {min_a}A")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("理論下限", f"HK${r.theoretical_amount:,}",
              f"{r.theoretical_bets} 注 × $5")
    m2.metric("實際最低可行金額", f"HK${r.actual_amount:,}",
              f"比理論下限多 HK${r.gap_vs_theoretical:,}" if r.gap_vs_theoretical else "已達理論下限")
    m3.metric("逐項購買（每組合一張票）", f"HK${r.naive_amount:,}",
              f"聰明買法慳 HK${r.saving_vs_naive:,}")
    m4.metric("實際購買注數", f"{r.actual_bets} 注",
              f"去重覆蓋 {r.theoretical_bets} 注")
    st.caption(f"求解：{r.solver}。最優解可能不唯一——書中 p.281 的買法是其中一種最優解，本程式的買法與其總金額相同。")

    st.markdown("**八種 A/B 組合注數表**")
    st.dataframe(
        [{"組合": p.code, "A 馬關數": f"{p.n_a}A", "注數": p.bets,
          "是否購買": "✅ 購買" if p.required else "❌ 不買（0A／未達要求）"}
         for p in r.patterns],
        width="stretch", hide_index=True,
    )

    st.markdown("**最優彩票（合併後）**")
    rows = []
    for j, t in enumerate(r.tickets, start=1):
        rows.append([f"第{j}張", _fmt_horses(t.legs[0]), _fmt_horses(t.legs[1]),
                     _fmt_horses(t.legs[2]), "、".join(t.covers), t.bets, t.unit, t.amount])
    st.dataframe(
        [{"彩票": x[0], "頭關": x[1], "次關": x[2], "尾關": x[3], "覆蓋組合": x[4],
          "注數": x[5], "每注": f"${x[6]}", "彩票金額": f"${x[7]:,}"} for x in rows],
        width="stretch", hide_index=True,
    )
    st.success(f"合共 {len(r.tickets)} 張彩票，{r.actual_bets} 注，總金額 **HK${r.actual_amount:,}**。"
               f"逐項購買要 HK${r.naive_amount:,}，聰明買法慳 HK${r.saving_vs_naive:,}。")

    col_dl1, col_dl2, col_dl3 = st.columns(3)
    with col_dl1:
        st.download_button("⬇️ 下載彩票 CSV", _tickets_csv(rows),
                           file_name="triple_trio_tickets.csv", mime="text/csv")
    with col_dl2:
        detail = []
        if r.actual_bets <= 5000:
            for j, t in enumerate(r.tickets, start=1):
                for bet in enumerate_triple_bets(t):
                    detail.append([f"第{j}張", *bet, t.unit, t.amount])
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["彩票", "頭關馬號", "次關馬號", "尾關馬號", "每注金額(HK$)", "彩票金額(HK$)"])
            w.writerows(detail)
            st.download_button("⬇️ 下載逐注明細 CSV", buf.getvalue(),
                               file_name="triple_trio_detail.csv", mime="text/csv")
        else:
            st.caption("逐注明細超過 5000 注，不提供下載。")
    with col_dl3:
        payload = {
            "bet_type": "Triple Trio 三寶", "min_a": min_a,
            "legs": [{"leg": LEG_NAMES[i], "A": a_legs[i], "B": b_legs[i]}
                     for i in range(3)],
            "theoretical": {"bets": r.theoretical_bets, "amount_hkd": r.theoretical_amount},
            "naive_amount_hkd": r.naive_amount,
            "actual": {"bets": r.actual_bets, "amount_hkd": r.actual_amount},
            "solver": r.solver,
            "tickets": [{"ticket": j, "legs": [list(t.legs[i]) for i in range(3)],
                         "covers": list(t.covers), "bets": t.bets,
                         "unit_hkd": t.unit, "amount_hkd": t.amount}
                        for j, t in enumerate(r.tickets, start=1)],
        }
        st.download_button("⬇️ 下載結果 JSON", _json_bytes(payload),
                           file_name="triple_trio_result.json", mime="application/json")

# ---------------------------------------------------------------------------
# 三T結果
# ---------------------------------------------------------------------------
if calc and is_triple_t:
    try:
        validate_legs(a_legs, b_legs, min_total_per_leg=3)
        rt = solve_triple_t(a_legs, b_legs, min_a)
    except ValueError as e:
        st.error(str(e))
        st.stop()

    for w in rt.warnings:
        st.warning(w)
    st.subheader(f"結果：三T，每關三甲至少 {min_a} 匹 A 馬")

    m1, m2, m3 = st.columns(3)
    m1.metric("總注數", f"{rt.total_bets} 注",
              " × ".join(str(lg.bets) for lg in rt.legs) + "（三關三甲包互串）")
    m2.metric("理論下限", f"HK${rt.theoretical_amount:,}", f"{rt.total_bets} 注 × $2")
    m3.metric("最優方案", f"HK${rt.best_option.amount:,}", rt.best_option.name)

    st.markdown("**每關三甲包**（三甲內含 k 匹 A 馬的組合數 = C(A,k)×C(B,3-k)）")
    st.dataframe(
        [{"關": LEG_NAMES[lg.leg], "A 馬數": lg.a_count, "B 馬數": lg.b_count,
          "3A": lg.by_k.get(3, 0), "2A": lg.by_k.get(2, 0),
          "1A": lg.by_k.get(1, 0), "0A": lg.by_k.get(0, 0),
          "三甲包注數": lg.bets}
         for lg in rt.legs],
        width="stretch", hide_index=True,
    )

    st.markdown("**方案比較**（加注只用你已選的馬擴大覆蓋，不會加入新馬號）")
    opts = []
    if rt.base_option:
        opts.append(rt.base_option)
    if rt.padded_option:
        opts.append(rt.padded_option)
    st.dataframe(
        [{"方案": o.name, "每關包注數": " × ".join(map(str, o.leg_bets)),
          "總注數": o.total_bets, "每注": f"${o.unit}",
          "總金額": f"${o.amount:,}",
          "是否最優": "⭐ 最優" if o is rt.best_option else ""}
         for o in opts],
        width="stretch", hide_index=True,
    )
    best = rt.best_option
    if rt.padded_option is not None and best is rt.padded_option:
        st.success(f"建議：**{best.name}**，{best.note}總金額 HK${best.amount:,}，"
                   f"比不加注慳 HK${rt.base_option.amount - best.amount:,}。")
    elif rt.padded_option is not None:
        st.info(f"加注方案要 HK${rt.padded_option.amount:,}，比不加注（HK${rt.base_option.amount:,}）貴，"
                f"建議維持**{best.name}**。{rt.padded_option.note}")
    else:
        st.info(f"{best.note}總金額 HK${best.amount:,}。")

    with st.expander("📖 書中三T原例對照（p.319，組合包層 A/B）"):
        st.json(BOOK_TRIPLE_T_P319)
        st.caption("書中三T的 A/B 是組合包（A=主力組合，B=配腳組合），要求起碼中兩場主力組合；"
                   "本程式的三T是用戶指定的馬匹層 A/B 模型（每關 A 馬/B 馬 → 三甲包互串），"
                   "兩者精神相同（用最少金額覆蓋最大可能組合），但計算單位不同，請勿直接對比注數。")

    def _triples_for_leg(i, level):
        a = sorted(set(a_legs[i]))
        b = sorted(set(b_legs[i]))
        all_horses = a + b
        a_set = set(a)
        out = []
        for combo in itertools.combinations(sorted(all_horses), 3):
            k = sum(1 for h in combo if h in a_set)
            if k >= level:
                out.append(list(combo))
        return out

    col_dl1, col_dl2 = st.columns(2)
    with col_dl1:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["方案", "頭關包注數", "次關包注數", "尾關包注數",
                    "總注數", "每注金額(HK$)", "總金額(HK$)", "備註"])
        for o in opts:
            w.writerow([o.name, *o.leg_bets, o.total_bets, o.unit, o.amount, o.note])
        st.download_button("⬇️ 下載方案比較 CSV", buf.getvalue(),
                           file_name="triple_t_options.csv", mime="text/csv")
    with col_dl2:
        payload = {
            "bet_type": "Triple T 三T", "min_a_per_leg": min_a,
            "legs": [{"leg": LEG_NAMES[i], "A": a_legs[i], "B": b_legs[i],
                      "trio_counts_by_k": {str(k): v for k, v in rt.legs[i].by_k.items()},
                      "package_bets": rt.legs[i].bets,
                      "triples": _triples_for_leg(i, min_a)}
                     for i in range(3)],
            "total_bets": rt.total_bets,
            "theoretical_amount_hkd": rt.theoretical_amount,
            "options": [{"name": o.name, "levels": list(o.levels),
                         "leg_bets": list(o.leg_bets), "total_bets": o.total_bets,
                         "unit_hkd": o.unit, "amount_hkd": o.amount,
                         "extra_bets": o.extra_bets, "note": o.note} for o in opts],
            "best_option": rt.best_option.name,
            "book_reference_p319": BOOK_TRIPLE_T_P319,
            "note_10_unit": "三T不足 50 注時以 $10 一注計，是用戶指定的設計，書中三T一節未提 $10。",
        }
        st.download_button("⬇️ 下載結果 JSON（含每關三甲組合）", _json_bytes(payload),
                           file_name="triple_t_result.json", mime="application/json")

# ---------------------------------------------------------------------------
# 六環彩結果
# ---------------------------------------------------------------------------
if calc and is_sixup:
    try:
        validate_legs(a_legs, b_legs, min_total_per_leg=1)
        r6 = solve_six_up(a_legs, b_legs, min_a)
    except ValueError as e:
        st.error(str(e))
        st.stop()

    for w in r6.warnings:
        st.warning(w)
    st.subheader(f"結果：六環彩，買 {min_a}A")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("理論下限", f"HK${r6.theoretical_amount:,}",
              f"{r6.theoretical_bets} 注 × $2")
    m2.metric("實際最低可行金額", f"HK${r6.actual_amount:,}",
              f"比理論下限多 HK${r6.gap_vs_theoretical:,}" if r6.gap_vs_theoretical else "已達理論下限")
    m3.metric("逐項購買（每組合一張票）", f"HK${r6.naive_amount:,}",
              f"聰明買法慳 HK${r6.saving_vs_naive:,}")
    m4.metric("實際購買注數", f"{r6.actual_bets} 注",
              f"去重覆蓋 {r6.theoretical_bets} 注；重複／額外 {r6.duplicated_bets} 注")
    st.caption(f"求解：{r6.solver}。書中 9.3 程式用啟發式找合併買法，作者指窮舉需時約一天（p.308）；"
               "本程式以整數規劃精確求解，六環彩亦只需零點幾秒。最優解可能不唯一，總金額相同即可。")

    st.markdown("**七個級別注數表**（書 p.299-300 的 9.2 計數器格式）")
    class_rows = []
    cumulative = 0
    for k in range(6, -1, -1):
        pats = [p for p in r6.patterns if p.n_a == k]
        total = sum(p.bets for p in pats)
        cumulative += total
        per = sorted({p.bets for p in pats})
        per_txt = f"{per[0]}" if len(per) == 1 else f"{per[0]}–{per[-1]}"
        class_rows.append({
            "級別": f"{k}A", "組合數": len(pats), "每組合注數": per_txt,
            "總注數": total, "或以上累計注數": cumulative,
            "是否購買": "✅ 購買" if k >= min_a else "❌ 不買",
        })
    st.dataframe(class_rows, width="stretch", hide_index=True)

    st.markdown("**最優彩票（合併後）**")
    rows6 = []
    for j, t in enumerate(r6.tickets, start=1):
        covers_txt = "、".join(t.covers[:4]) + ("…" if len(t.covers) > 4 else "")
        rows6.append([f"第{j}張"] + [_fmt_horses(t.legs[i]) for i in range(6)]
                     + [f"{len(t.covers)} 個組合（{covers_txt}）", t.bets, t.unit, t.amount])
    st.dataframe(
        [{"彩票": x[0], **{SIXUP_LEG_NAMES[i]: x[1 + i] for i in range(6)},
          "覆蓋組合": x[7], "注數": x[8], "每注": f"${x[9]}", "彩票金額": f"${x[10]:,}"}
         for x in rows6],
        width="stretch", hide_index=True,
    )
    st.success(f"合共 {len(r6.tickets)} 張彩票，{r6.actual_bets} 注，總金額 **HK${r6.actual_amount:,}**。"
               f"逐項購買要 HK${r6.naive_amount:,}，聰明買法慳 HK${r6.saving_vs_naive:,}。")
    if r6.extra_patterns:
        st.info(f"合併彩票順帶覆蓋了 {len(r6.extra_patterns)} 個非要求組合，"
                "所有要求組合均已覆蓋，沒有遺漏（書 p.301-302 所述合併買法的已知取捨）。")

    with st.expander("📖 書中對照：9.3 程式與分級單位"):
        st.markdown(
            """
- **9.3 例子**（六關 B 馬 2,3,4,5,6,7，買 3A）：理論 1988 注、$3,976；
  逐項購買 $5,646；書中程式做到 $3,976，本程式同為 **$3,976**（20 張票，零重複）。
- **第二例**（B 馬 2,2,3,3,4,4，買 3A）：理論 668 注、$1,336；
  書中「Every Combo Bet 1」$2,388、「Lowest $3C」再手動調整後 $2,252，
  書中明言 $2,252 未必最低；本程式整數規劃求得 **$1,960**，比書中慳 $292。
- **每關 1A3B，買 3A**：理論 694 注、$1,388；逐項 $3,700；本程式 **$2,200**。
- **每關 1A3B，買 2A**：理論 1909 注，本程式 **$3,818**（= 理論下限）。
- **分級單位**（推斷規則）：≥50 注 $2、34–49 注 $3、25–33 注 $4、20–24 注 $5、不足 20 注 $10，
  即取 $2/$3/$4/$5/$10 中最小的、使「注數 × 每注 ≥ $100」者。
- **目標是六寶獎**，不是正獎；資金管理見上方概念說明（p.310）。
            """
        )

    col_dl1, col_dl2, col_dl3 = st.columns(3)
    with col_dl1:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["彩票"] + SIXUP_LEG_NAMES + ["覆蓋組合", "注數", "每注金額(HK$)", "彩票金額(HK$)"])
        for j, t in enumerate(r6.tickets, start=1):
            w.writerow([f"第{j}張"] + [_fmt_horses(t.legs[i]) for i in range(6)]
                       + [";".join(t.covers), t.bets, t.unit, t.amount])
        st.download_button("⬇️ 下載彩票 CSV", buf.getvalue(),
                           file_name="six_up_tickets.csv", mime="text/csv")
    with col_dl2:
        if r6.actual_bets <= 5000:
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["彩票"] + [f"第{i + 1}關馬號" for i in range(6)]
                       + ["每注金額(HK$)", "彩票金額(HK$)"])
            for j, t in enumerate(r6.tickets, start=1):
                for bet in enumerate_sixup_bets(t):
                    w.writerow([f"第{j}張", *bet, t.unit, t.amount])
            st.download_button("⬇️ 下載逐注明細 CSV", buf.getvalue(),
                               file_name="six_up_detail.csv", mime="text/csv")
        else:
            st.caption("逐注明細超過 5000 注，不提供下載。")
    with col_dl3:
        payload = {
            "bet_type": "Six Up 六環彩", "min_a": min_a,
            "legs": [{"leg": SIXUP_LEG_NAMES[i], "A": a_legs[i], "B": b_legs[i]}
                     for i in range(6)],
            "theoretical": {"bets": r6.theoretical_bets, "amount_hkd": r6.theoretical_amount},
            "naive_amount_hkd": r6.naive_amount,
            "actual": {"bets": r6.actual_bets, "amount_hkd": r6.actual_amount,
                       "duplicated_bets": r6.duplicated_bets},
            "extra_patterns_covered": list(r6.extra_patterns),
            "solver": r6.solver,
            "tickets": [{"ticket": j, "legs": [list(t.legs[i]) for i in range(6)],
                         "covers": list(t.covers), "bets": t.bets,
                         "unit_hkd": t.unit, "amount_hkd": t.amount}
                        for j, t in enumerate(r6.tickets, start=1)],
        }
        st.download_button("⬇️ 下載結果 JSON", _json_bytes(payload),
                           file_name="six_up_result.json", mime="application/json")

st.divider()
st.caption("免責聲明：本程式只計算投注金額組合，不預測賽果、不保證中獎；門檻按書中示例設計，"
           "馬會規則可能更改，下注前請以香港賽馬會最新公佈為準。理性投注，量力而為。")
