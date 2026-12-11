# -*- coding: utf-8 -*-
"""
香港賽馬大彩池聰明投注系統 — 核心計算模組 smartbet.py

依據《計得精彩——賽馬的統計及數學方法》第九章「大彩池的投注策略」
（馬膽式投注概念）設計。

核心概念（書中 p.275-281）
----------------------------
* 每關的馬分為兩類：A 馬（馬膽，較有信心）與 B 馬（邊線馬）。
* 三寶的三關互串有 8 種 A/B 組合：AAA、AAB、ABA、BAA、ABB、BAB、BBA、BBB，
  按 A 馬數目分為 3A、2A、1A、0A。
* 「買 1A」= 要求至少一關由 A 馬勝出（即覆蓋全部 3A/2A/1A 組合，
  捨棄 0A 的 BBB）；「買 2A」= 要求至少兩關由 A 馬勝出。
* 每張彩票的買法是每關填一組馬（A、B 或 A+B），注數 = 三關馬數相乘。
* 書中門檻是「注數門檻」（$100 只是推算出來的每張最低總額，
  書中並無明文寫出 $100 規則）：
    - 三寶：每張滿 20 注可買 $5 一注，否則 $10 一注。
    - 三T：每張滿 50 注可買 $2 一注（書 p.318-319）。
* 三T 的 $10 對比是「用戶指定」的設計（不足 50 注時以 $10 一注計，
  類比三寶不足注數時的單位）：書中三T一節只提 $2／50 注門檻，
  並無 $10 的說法，本程式會在介面明確標示這一點。
* 書中三T的 A/B 是「組合包」而非馬匹（p.319：A = 主力組合，
  B = 配腳組合；要求起碼中兩場主力組合），書中例子為 24,300 注、
  $48,600；本程式的三T採用「用戶指定」的馬匹層 A/B 模型
  （每關 A 馬/B 馬 -> 三甲包互串），並在介面附書中原例作對照。
  書中另有分組經驗：每關每個組合至少 4 注（4x4x4=64），
  主力組合約 10-20 注一組（p.319）。

三寶最佳化：整數規劃（Integer Programming）
-------------------------------------------
* 候選彩票：每關 3 種填法（A / B / A+B），共 3^3 = 27 張。
* 二元變數 x_t：是否買候選彩票 t；目標：min sum(彩票金額_t * x_t)，
  約束：每個「需要覆蓋」的 A/B 組合至少被一張已買彩票覆蓋一次。
* 以 scipy.optimize.milp（HiGHS）求解；同時以窮舉 DP（bitmask set-cover）
  交叉驗證，兩者最優值必須一致，否則以 DP 為準並標示。

三T最佳化
----------
* 三T = 三關「三重彩（Trio）」互串：每關從所選馬中取 3 匹為三甲，
  不計名次（組合 C(n,3)），按三甲內 A 馬數目分級。
* 每關三甲包 = 該關所有符合「至少 k 匹 A 馬」的三甲組合；
  三T 總注數 = 三關三甲包注數相乘。
* 門檻比較：總注數 < 50 時，比較
    (a) 不加注：N 注 x $10；(b) 加注：放寬個別關的 A 馬要求
    （1A -> 0A，即把全 B 三甲也包進來），以最小的擴大後注數 N' >= 50
    買 $2，金額 2*N'。取較便宜者。
* 注意：加注是「用同一批你已選的馬」擴大覆蓋，不會憑空加入新馬號。

本模組不依賴 Streamlit，可獨立測試。
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

# ---------------------------------------------------------------------------
# 門檻常數（書中示例）
# ---------------------------------------------------------------------------
TRIPLE_MIN_BETS_FOR_LOW = 20   # 三寶：滿 20 注可買 $5
TRIPLE_UNIT_LOW = 5            # 三寶低單位
TRIPLE_UNIT_HIGH = 10          # 三寶 / 三T 高單位（注數不足時）
TRIPLE_T_MIN_BETS_FOR_LOW = 50  # 三T：滿 50 注可買 $2
TRIPLE_T_UNIT_LOW = 2           # 三T 低單位
TRIPLE_T_UNIT_HIGH = 10         # 三T 高單位（不足 50 注時，用戶指定的 $10 單位）
TICKET_MIN_TOTAL = 100          # 推算值：20注x$5 = 50注x$2 = $100（書中只寫注數門檻）
MAX_HORSE_NO = 14               # 香港每場最多 14 匹

LEG_NAMES = ["頭關", "次關", "尾關"]
PATTERN_CODES = ["AAA", "AAB", "ABA", "BAA", "ABB", "BAB", "BBA", "BBB"]


# ---------------------------------------------------------------------------
# 輸入解析
# ---------------------------------------------------------------------------
def parse_horses(text: str) -> List[int]:
    """解析「1,2,5」/「1 2 5」/「1、2、5」為馬號 list。

    驗證：1-14 的整數、不可重複。空字串回傳 []。
    """
    if text is None:
        return []
    cleaned = str(text).replace("、", ",").replace(";", ",").replace("，", ",")
    parts = [p.strip() for p in cleaned.replace(" ", ",").split(",") if p.strip()]
    nums: List[int] = []
    for p in parts:
        try:
            n = int(p)
        except ValueError:
            raise ValueError(f"「{p}」不是馬號，請輸入 1-{MAX_HORSE_NO} 的數字，以逗號分隔。")
        if not 1 <= n <= MAX_HORSE_NO:
            raise ValueError(f"馬號 {n} 超出範圍（1-{MAX_HORSE_NO}）。")
        if n in nums:
            raise ValueError(f"馬號 {n} 重複輸入。")
        nums.append(n)
    return sorted(nums)


def validate_legs(a_legs: Sequence[Sequence[int]],
                  b_legs: Sequence[Sequence[int]],
                  min_total_per_leg: int = 1) -> None:
    """驗證各關 A/B 馬：每關 A 與 B 不可重疊，每關合共至少 min_total_per_leg 匹。
    關數不限於三關，六環彩傳入六關亦可。"""
    n = len(a_legs)
    if n == 0 or len(b_legs) != n:
        raise ValueError("關數不一致，請檢查輸入。")
    for i in range(n):
        name = LEG_NAMES[i] if n == 3 and i < len(LEG_NAMES) else f"第{i + 1}關"
        a, b = list(a_legs[i]), list(b_legs[i])
        overlap = set(a) & set(b)
        if overlap:
            raise ValueError(f"{name}的 A 馬與 B 馬重疊：{sorted(overlap)}，請分開。")
        if len(a) + len(b) < min_total_per_leg:
            raise ValueError(f"{name}至少要選 {min_total_per_leg} 匹馬。")


# ---------------------------------------------------------------------------
# 三寶 Triple Trio
# ---------------------------------------------------------------------------
@dataclass
class TrioPattern:
    code: str          # 如 "AAB"
    n_a: int           # A 馬關數
    bets: int          # 該組合注數 = 三關相應馬數相乘
    required: bool     # 是否需要覆蓋（依買幾 A 而定）


@dataclass
class TripleTicket:
    """一張三寶彩票：每關填 A / B / A+B 三種之一。"""
    choices: Tuple[str, str, str]      # 每關 'A' / 'B' / 'AB'
    legs: Tuple[Tuple[int, ...], Tuple[int, ...], Tuple[int, ...]]
    covers: Tuple[str, ...]            # 覆蓋的需要組合（如 AAA、AAB）
    bets: int
    unit: int
    amount: int

    def label(self) -> str:
        return "、".join(
            f"{LEG_NAMES[i]}[{','.join(map(str, self.legs[i])) or '—'}]"
            for i in range(3)
        )


@dataclass
class TripleTrioResult:
    patterns: List[TrioPattern] = field(default_factory=list)
    min_a: int = 1
    theoretical_bets: int = 0      # 需要覆蓋的總注數（去重）
    theoretical_amount: int = 0    # 理論下限 = theoretical_bets x $5
    naive_amount: int = 0          # 逐項購買（每組合一張票）的總金額
    naive_tickets: List[TripleTicket] = field(default_factory=list)
    tickets: List[TripleTicket] = field(default_factory=list)  # 最優彩票
    actual_bets: int = 0           # 實際購買注數（計重複覆蓋）
    actual_amount: int = 0         # 實際最低可行金額
    solver: str = ""
    warnings: List[str] = field(default_factory=list)

    @property
    def saving_vs_naive(self) -> int:
        return self.naive_amount - self.actual_amount

    @property
    def gap_vs_theoretical(self) -> int:
        return self.actual_amount - self.theoretical_amount


def triple_unit(bets: int) -> int:
    """三寶每注金額：滿 20 注 $5，否則 $10（20x$5=$100 是推算的每張最低總額）。"""
    return TRIPLE_UNIT_LOW if bets >= TRIPLE_MIN_BETS_FOR_LOW else TRIPLE_UNIT_HIGH


def triple_trio_patterns(a_legs, b_legs, min_a: int) -> List[TrioPattern]:
    a_n = [len(a) for a in a_legs]
    b_n = [len(b) for b in b_legs]
    out: List[TrioPattern] = []
    for code in PATTERN_CODES:
        bets = 1
        for i, ch in enumerate(code):
            bets *= a_n[i] if ch == "A" else b_n[i]
        n_a = code.count("A")
        out.append(TrioPattern(code=code, n_a=n_a, bets=bets,
                               required=(n_a >= min_a and bets > 0)))
    return out


def _candidate_tickets(a_legs, b_legs,
                       required_codes: List[str]) -> List[TripleTicket]:
    """枚舉 27 張候選彩票（每關 A / B / A+B），只保留覆蓋到需要組合者。"""
    req_index = {c: i for i, c in enumerate(required_codes)}
    seen: Dict[Tuple[Tuple[int, ...], ...], TripleTicket] = {}
    for choices in itertools.product(["A", "B", "AB"], repeat=3):
        legs: List[Tuple[int, ...]] = []
        for i, ch in enumerate(choices):
            if ch == "A":
                legs.append(tuple(a_legs[i]))
            elif ch == "B":
                legs.append(tuple(b_legs[i]))
            else:
                legs.append(tuple(sorted(set(a_legs[i]) | set(b_legs[i]))))
        bets = math.prod(len(lg) for lg in legs)
        if bets == 0:
            continue
        covers = []
        for code in required_codes:
            ok = True
            for i, ch in enumerate(code):
                if choices[i] == "A" and ch != "A":
                    ok = False
                elif choices[i] == "B" and ch != "B":
                    ok = False
            if ok:
                covers.append(code)
        if not covers:
            continue
        unit = triple_unit(bets)
        key = tuple(legs)
        ticket = TripleTicket(choices=choices, legs=tuple(legs),
                              covers=tuple(covers), bets=bets,
                              unit=unit, amount=bets * unit)
        # 同一組馬號只留一張（不同填法寫出同一組馬時金額相同）
        if key not in seen:
            seen[key] = ticket
    return list(seen.values())


def _solve_set_cover_dp(required_codes: List[str],
                        tickets: List[TripleTicket]) -> Tuple[int, List[TripleTicket]]:
    """bitmask DP 精確求解 set-cover：覆蓋全部需要組合的最低總金額。

    狀態為已覆蓋組合的 bitmask（最多 7 個需要組合 -> 128 個狀態），
    對每張候選票做 0/1 更新，保證最優。"""
    full = (1 << len(required_codes)) - 1
    idx = {c: i for i, c in enumerate(required_codes)}
    # dp[mask] = (cost, ticket_indices)
    dp: Dict[int, Tuple[int, Tuple[int, ...]]] = {0: (0, ())}
    for ti, t in enumerate(tickets):
        mask_t = 0
        for c in t.covers:
            mask_t |= 1 << idx[c]
        for mask, (cost, chosen) in list(dp.items()):
            nmask = mask | mask_t
            ncost = cost + t.amount
            if nmask not in dp or ncost < dp[nmask][0]:
                dp[nmask] = (ncost, chosen + (ti,))
    if full not in dp:
        raise ValueError("找不到覆蓋全部組合的買法，請檢查輸入。")
    cost, chosen = dp[full]
    return cost, [tickets[i] for i in chosen]


def _solve_set_cover_milp(required_codes: List[str],
                          tickets: List[TripleTicket]) -> Optional[Tuple[int, List[TripleTicket]]]:
    """以 scipy.optimize.milp 解同一整數規劃（0/1 變數），成功時回傳解。

    min sum(amount_t * x_t)  s.t. 每個需要組合至少被一張票覆蓋，x_t in {0,1}。
    失敗（未安裝 scipy 等）時回傳 None，由 DP 接手。
    """
    try:
        import numpy as np
        from scipy.optimize import Bounds, LinearConstraint, milp
    except Exception:
        return None
    n_pat, n_tik = len(required_codes), len(tickets)
    if n_tik == 0:
        return None
    cover = np.zeros((n_pat, n_tik))
    for j, t in enumerate(tickets):
        for c in t.covers:
            cover[required_codes.index(c), j] = 1.0
    costs = np.array([t.amount for t in tickets], dtype=float)
    try:
        res = milp(c=costs,
                   integrality=np.ones(n_tik),
                   bounds=Bounds(np.zeros(n_tik), np.ones(n_tik)),
                   constraints=LinearConstraint(cover, lb=np.ones(n_pat),
                                                ub=np.full(n_pat, np.inf)))
    except Exception:
        return None
    if not getattr(res, "success", False) or res.x is None:
        return None
    chosen = [tickets[j] for j in range(n_tik) if res.x[j] > 0.5]
    covered = {c for t in chosen for c in t.covers}
    if set(required_codes) - covered:
        return None
    return int(round(float(res.fun))), chosen


def solve_triple_trio(a_legs: Sequence[Sequence[int]],
                      b_legs: Sequence[Sequence[int]],
                      min_a: int = 1) -> TripleTrioResult:
    """三寶最佳化主程式。min_a=1 為「買 1A」，=2 為「買 2A」。"""
    if min_a not in (1, 2):
        raise ValueError("買幾 A 只可選 1 或 2。")
    validate_legs(a_legs, b_legs, min_total_per_leg=1)
    a_legs = [list(a) for a in a_legs]
    b_legs = [list(b) for b in b_legs]
    patterns = triple_trio_patterns(a_legs, b_legs, min_a)
    required = [p for p in patterns if p.required]
    if not required:
        raise ValueError("按此 A/B 分法，沒有任何組合符合「買 %dA」的要求，"
                         "請檢查每關是否至少有一匹 A 馬。" % min_a)
    warnings: List[str] = []
    impossible = [p.code for p in patterns if p.n_a >= min_a and p.bets == 0]
    if impossible:
        warnings.append(f"以下組合因某關沒有該類馬而注數為 0，已略過：{', '.join(impossible)}。")

    required_codes = [p.code for p in required]
    theoretical_bets = sum(p.bets for p in required)
    theoretical_amount = theoretical_bets * TRIPLE_UNIT_LOW

    # 逐項購買：每個需要組合各買一張票
    naive_tickets: List[TripleTicket] = []
    for p in required:
        legs = tuple(
            tuple(a_legs[i]) if ch == "A" else tuple(b_legs[i])
            for i, ch in enumerate(p.code)
        )
        unit = triple_unit(p.bets)
        naive_tickets.append(TripleTicket(
            choices=tuple(p.code), legs=legs, covers=(p.code,),
            bets=p.bets, unit=unit, amount=p.bets * unit))
    naive_amount = sum(t.amount for t in naive_tickets)

    # 整數規劃求最優合併買法
    candidates = _candidate_tickets(a_legs, b_legs, required_codes)
    milp_sol = _solve_set_cover_milp(required_codes, candidates)
    dp_cost, dp_tickets = _solve_set_cover_dp(required_codes, candidates)
    if milp_sol is not None:
        milp_cost, milp_tickets = milp_sol
        if milp_cost != dp_cost:
            warnings.append(f"整數規劃（MILP）最優 ${milp_cost} 與 DP 驗證 ${dp_cost} "
                            f"不一致，已採用較保守的 DP 結果。")
            tickets, actual_amount, solver = dp_tickets, dp_cost, "DP（MILP 不一致，已覆核）"
        else:
            tickets, actual_amount, solver = milp_tickets, milp_cost, "整數規劃 MILP（HiGHS），DP 交叉驗證一致"
    else:
        tickets, actual_amount, solver = dp_tickets, dp_cost, "DP 精確求解（set-cover，等同整數規劃最優解）"

    # 為顯示穩定：按注數由大至小排列彩票（不影響最優性）
    tickets = sorted(tickets, key=lambda t: (-t.bets, t.label()))

    return TripleTrioResult(
        patterns=patterns, min_a=min_a,
        theoretical_bets=theoretical_bets,
        theoretical_amount=theoretical_amount,
        naive_amount=naive_amount, naive_tickets=naive_tickets,
        tickets=tickets,
        actual_bets=sum(t.bets for t in tickets),
        actual_amount=actual_amount, solver=solver, warnings=warnings)


def enumerate_triple_bets(ticket: TripleTicket) -> List[Tuple[int, int, int]]:
    """列出某張三寶彩票的每一注（頭關馬號，次關馬號，尾關馬號）。"""
    return list(itertools.product(*ticket.legs))


# ---------------------------------------------------------------------------
# 三T Triple T（每關三甲包互串）
# ---------------------------------------------------------------------------
@dataclass
class TrioLegPackage:
    leg: int                 # 0,1,2
    a_count: int
    b_count: int
    min_a: int               # 該包要求三甲內至少幾匹 A 馬
    by_k: Dict[int, int]     # 三甲內含 k 匹 A 馬的組合數
    bets: int                # 該關三甲包注數


@dataclass
class TripleTOption:
    name: str                # 「不加注買 $10」/「加注至 50 注買 $2」
    levels: Tuple[int, int, int]   # 每關放寬後的 min_a
    leg_bets: Tuple[int, int, int]
    total_bets: int
    unit: int
    amount: int
    extra_bets: int = 0      # 相對原覆蓋多買的注數
    note: str = ""


@dataclass
class TripleTResult:
    min_a: int = 1
    legs: List[TrioLegPackage] = field(default_factory=list)
    total_bets: int = 0
    theoretical_amount: int = 0   # 理論下限 = 總注數 x $2
    base_option: Optional[TripleTOption] = None
    padded_option: Optional[TripleTOption] = None
    best_option: Optional[TripleTOption] = None
    warnings: List[str] = field(default_factory=list)


def trio_counts_by_k(a_count: int, b_count: int) -> Dict[int, int]:
    """某關三甲內含 k 匹 A 馬的組合數：C(a,k) * C(b,3-k)。"""
    out: Dict[int, int] = {}
    for k in range(0, 4):
        if 0 <= k <= a_count and 0 <= 3 - k <= b_count:
            out[k] = math.comb(a_count, k) * math.comb(b_count, 3 - k)
    return out


def trio_package_bets(a_count: int, b_count: int, min_a: int) -> int:
    by_k = trio_counts_by_k(a_count, b_count)
    return sum(v for k, v in by_k.items() if k >= min_a)


def triple_t_unit(total_bets: int) -> int:
    """三T每注金額：滿 50 注 $2，否則按用戶指定以 $10 計
    （50x$2=$100 是推算的每張最低總額；書中三T一節未提 $10）。"""
    return TRIPLE_T_UNIT_LOW if total_bets >= TRIPLE_T_MIN_BETS_FOR_LOW else TRIPLE_T_UNIT_HIGH


def solve_triple_t(a_legs: Sequence[Sequence[int]],
                   b_legs: Sequence[Sequence[int]],
                   min_a: int = 1) -> TripleTResult:
    """三T最佳化主程式。min_a=1 為每關三甲至少 1 匹 A 馬，=2 為至少 2 匹。"""
    if min_a not in (1, 2):
        raise ValueError("三T每關至少幾匹 A 馬只可選 1 或 2。")
    validate_legs(a_legs, b_legs, min_total_per_leg=3)
    a_legs = [list(a) for a in a_legs]
    b_legs = [list(b) for b in b_legs]
    warnings: List[str] = []
    legs: List[TrioLegPackage] = []
    for i in range(3):
        a_n, b_n = len(a_legs[i]), len(b_legs[i])
        by_k = trio_counts_by_k(a_n, b_n)
        bets = sum(v for k, v in by_k.items() if k >= min_a)
        if bets == 0:
            raise ValueError(
                f"{LEG_NAMES[i]}共 {a_n + b_n} 匹（{a_n}A{b_n}B），"
                f"湊不出「三甲至少 {min_a} 匹 A 馬」的組合，請加馬或改買 1A。")
        legs.append(TrioLegPackage(leg=i, a_count=a_n, b_count=b_n,
                                   min_a=min_a, by_k=by_k, bets=bets))
    total_bets = math.prod(lg.bets for lg in legs)
    theoretical_amount = total_bets * TRIPLE_T_UNIT_LOW
    for lg in legs:
        if lg.bets < 4:
            warnings.append(
                f"{LEG_NAMES[lg.leg]}的三甲包只有 {lg.bets} 注：書中經驗（p.319）"
                f"建議每關每個組合至少 4 注（4x4x4=64），主力組合約 10-20 注一組，"
                f"否則互串後不易達到 50 注門檻；可考慮該關多選馬匹。")

    base_unit = triple_t_unit(total_bets)
    base = TripleTOption(
        name="不加注買 $10" if base_unit == TRIPLE_T_UNIT_HIGH else "直接買 $2（已滿 50 注）",
        levels=(min_a, min_a, min_a),
        leg_bets=tuple(lg.bets for lg in legs),
        total_bets=total_bets, unit=base_unit,
        amount=total_bets * base_unit,
        note="維持你原來的 A 馬要求，不擴大覆蓋。" if base_unit == TRIPLE_T_UNIT_HIGH
             else "總注數已滿 50 注，可直接用 $2 一注。")

    padded: Optional[TripleTOption] = None
    if total_bets < TRIPLE_T_MIN_BETS_FOR_LOW:
        # 放寬個別關的 min_a（1A->0A 或 2A->1A/0A），找注數剛好 >= 50 的最細擴大。
        best: Optional[Tuple[int, Tuple[int, int, int], Tuple[int, int, int]]] = None
        for levels in itertools.product(range(0, min_a + 1), repeat=3):
            if levels == (min_a, min_a, min_a):
                continue
            leg_bets = tuple(
                trio_package_bets(len(a_legs[i]), len(b_legs[i]), levels[i])
                for i in range(3))
            n = math.prod(leg_bets)
            if n >= TRIPLE_T_MIN_BETS_FOR_LOW:
                if best is None or n < best[0]:
                    best = (n, levels, leg_bets)
        if best is not None:
            n, levels, leg_bets = best
            base_leg_bets = tuple(lg.bets for lg in legs)
            relaxed = [LEG_NAMES[i] for i in range(3)
                       if levels[i] < min_a and leg_bets[i] > base_leg_bets[i]]
            padded = TripleTOption(
                name="加注至 50 注買 $2",
                levels=levels, leg_bets=leg_bets, total_bets=n, unit=TRIPLE_T_UNIT_LOW,
                amount=n * TRIPLE_T_UNIT_LOW, extra_bets=n - total_bets,
                note=f"放寬 { '、'.join(relaxed) } 的 A 馬要求（把全 B 三甲也包進來），"
                     f"以同一批已選馬匹把注數由 {total_bets} 注加大至 {n} 注，"
                     f"從而可用 $2 一注。")
        else:
            warnings.append("即使把三關的 A 馬要求全部放寬至 0A，總注數仍不足 50 注，"
                            "無法用加注換取 $2 一注；只能用 $10 一注，或每關多選馬匹。")

    best_option = base
    if padded is not None and padded.amount < base.amount:
        best_option = padded
    return TripleTResult(min_a=min_a, legs=legs, total_bets=total_bets,
                         theoretical_amount=theoretical_amount,
                         base_option=base, padded_option=padded,
                         best_option=best_option, warnings=warnings)


# ---------------------------------------------------------------------------
# 六環彩 Six Up（六關頭馬互串）
# ---------------------------------------------------------------------------
# 依據書中 p.297-310：
# * 六關，每關選頭馬；64 種 A/B 組合，按 A 馬關數分為 6A(1)、5A(6)、4A(15)、
#   3A(20)、2A(15)、1A(6)、0A(1) 七個級別。
# * 目標是六寶獎（佔派彩 50%），正獎（另外 50%）只是安慰獎（p.299）。
# * 每注金額分級（p.301、p.304 的例子：27 注買 $4、9 注買 $10、36 注買 $3、
#   64 注買 $2、24 注買 $5、40 注買 $3）：與「每張彩票總額須達 $100」
#   的推斷規則完全吻合——即在 $2、$3、$4、$5、$10 中取最小的、
#   使「注數 x 每注 >= $100」者，最高 $10。換算成分級表：
#   >=50 注 $2、34-49 注 $3、25-33 注 $4、20-24 注 $5、不足 20 注 $10。
#   （書中只列出例子數字，未明文寫出 $100 規則，此處列為推斷規則。）
# * 書中 9.3 程式用啟發式（Every Combo Bet 1 / Lowest $3C）找合併買法，
#   作者明言窮舉需時約一天（p.308）；本程式改用整數規劃（MILP）精確求解，
#   候選票同為每關 A / B / A+B，共 3^6 = 729 張。
SIXUP_LEGS = 6
SIXUP_LEG_NAMES = ["第一關", "第二關", "第三關", "第四關", "第五關", "第六關"]
SIXUP_UNITS = (2, 3, 4, 5, 10)
SIXUP_UNIT_LOW = 2


def sixup_unit(bets: int) -> int:
    """六環彩每注金額：取 $2/$3/$4/$5/$10 中最小的、使注數 x 每注 >= $100 者。

    分級：>=50 注 $2、34-49 注 $3、25-33 注 $4、20-24 注 $5、不足 20 注 $10。
    規則由書中例子數字推斷（見上），書中未明文寫出 $100。
    """
    for u in SIXUP_UNITS:
        if bets * u >= TICKET_MIN_TOTAL:
            return u
    return SIXUP_UNITS[-1]


@dataclass
class SixUpPattern:
    code: str          # 六個字母，如 "AAABBB"
    n_a: int
    bets: int
    required: bool


@dataclass
class SixUpTicket:
    """一張六環彩彩票：每關填 A / B / A+B 三種之一。"""
    choices: Tuple[str, ...]     # 長度 6，每關 'A' / 'B' / 'AB'
    legs: Tuple[Tuple[int, ...], ...]
    covers: Tuple[str, ...]      # 覆蓋的需要組合
    bets: int
    unit: int
    amount: int

    def label(self) -> str:
        return "、".join(
            f"{SIXUP_LEG_NAMES[i]}[{','.join(map(str, self.legs[i])) or '—'}]"
            for i in range(SIXUP_LEGS)
        )


@dataclass
class SixUpResult:
    patterns: List[SixUpPattern] = field(default_factory=list)
    min_a: int = 3
    theoretical_bets: int = 0
    theoretical_amount: int = 0   # 理論下限 = theoretical_bets x $2
    naive_amount: int = 0
    naive_tickets: List[SixUpTicket] = field(default_factory=list)
    tickets: List[SixUpTicket] = field(default_factory=list)
    actual_bets: int = 0          # 實際購買注數（計重複覆蓋及額外組合）
    actual_amount: int = 0
    duplicated_bets: int = 0      # 實際購買注數 - 理論注數（重複＋額外）
    extra_patterns: Tuple[str, ...] = ()  # 被合併彩票順帶覆蓋的非要求組合
    solver: str = ""
    warnings: List[str] = field(default_factory=list)

    @property
    def saving_vs_naive(self) -> int:
        return self.naive_amount - self.actual_amount

    @property
    def gap_vs_theoretical(self) -> int:
        return self.actual_amount - self.theoretical_amount


def sixup_patterns(a_legs, b_legs, min_a: int) -> List[SixUpPattern]:
    a_n = [len(a) for a in a_legs]
    b_n = [len(b) for b in b_legs]
    out: List[SixUpPattern] = []
    for chars in itertools.product("AB", repeat=SIXUP_LEGS):
        code = "".join(chars)
        bets = 1
        for i, ch in enumerate(code):
            bets *= a_n[i] if ch == "A" else b_n[i]
        n_a = code.count("A")
        out.append(SixUpPattern(code=code, n_a=n_a, bets=bets,
                                required=(n_a >= min_a and bets > 0)))
    return out


def _sixup_candidate_tickets(a_legs, b_legs,
                             required_codes: List[str]) -> List[SixUpTicket]:
    """枚舉 729 張候選彩票（每關 A / B / A+B），只保留覆蓋到需要組合者。"""
    seen: Dict[Tuple[Tuple[int, ...], ...], SixUpTicket] = {}
    for choices in itertools.product(["A", "B", "AB"], repeat=SIXUP_LEGS):
        legs: List[Tuple[int, ...]] = []
        for i, ch in enumerate(choices):
            if ch == "A":
                legs.append(tuple(a_legs[i]))
            elif ch == "B":
                legs.append(tuple(b_legs[i]))
            else:
                legs.append(tuple(sorted(set(a_legs[i]) | set(b_legs[i]))))
        bets = math.prod(len(lg) for lg in legs)
        if bets == 0:
            continue
        covers = []
        for code in required_codes:
            ok = True
            for i, ch in enumerate(code):
                if choices[i] == "A" and ch != "A":
                    ok = False
                elif choices[i] == "B" and ch != "B":
                    ok = False
            if ok:
                covers.append(code)
        if not covers:
            continue
        unit = sixup_unit(bets)
        key = tuple(legs)
        if key not in seen:
            seen[key] = SixUpTicket(choices=choices, legs=tuple(legs),
                                    covers=tuple(covers), bets=bets,
                                    unit=unit, amount=bets * unit)
    return list(seen.values())


def _solve_set_cover_greedy(required_codes: List[str],
                            tickets) -> Tuple[int, list]:
    """貪心 set-cover（MILP 不可用時的後備）：每次選「每覆蓋一個新組合
    成本最低」的彩票，覆蓋完成後刪走多餘彩票。結果未必最優，會明示。"""
    uncovered = set(required_codes)
    chosen: List = []
    pool = list(tickets)
    while uncovered:
        best, best_key = None, None
        for t in pool:
            new = len(uncovered & set(t.covers))
            if new == 0:
                continue
            key = (t.amount / new, -new, t.amount)
            if best_key is None or key < best_key:
                best, best_key = t, key
        if best is None:
            raise ValueError("找不到覆蓋全部組合的買法，請檢查輸入。")
        chosen.append(best)
        pool.remove(best)
        uncovered -= set(best.covers)
    # 刪走多餘彩票
    changed = True
    while changed:
        changed = False
        for t in list(chosen):
            rest = [x for x in chosen if x is not t]
            covered = {c for x in rest for c in x.covers}
            if set(required_codes) <= covered:
                chosen = rest
                changed = True
                break
    return sum(t.amount for t in chosen), chosen


def solve_six_up(a_legs: Sequence[Sequence[int]],
                 b_legs: Sequence[Sequence[int]],
                 min_a: int = 3) -> SixUpResult:
    """六環彩最佳化主程式。min_a = 買幾 A（起碼有幾關 A 馬勝出），可選 1-6，
    書中主例為買 3A；2A、4A 為集團常用（p.310）。"""
    if min_a not in (1, 2, 3, 4, 5, 6):
        raise ValueError("六環彩買幾 A 只可選 1 至 6。")
    if len(a_legs) != SIXUP_LEGS or len(b_legs) != SIXUP_LEGS:
        raise ValueError("六環彩必須輸入六關。")
    validate_legs(a_legs, b_legs, min_total_per_leg=1)
    a_legs = [list(a) for a in a_legs]
    b_legs = [list(b) for b in b_legs]
    patterns = sixup_patterns(a_legs, b_legs, min_a)
    required = [p for p in patterns if p.required]
    if not required:
        raise ValueError(f"按此 A/B 分法，沒有任何組合符合「買 {min_a}A」的要求，"
                         "請檢查每關是否至少有一匹 A 馬。")
    warnings: List[str] = []
    impossible = [p.code for p in patterns if p.n_a >= min_a and p.bets == 0]
    if impossible:
        warnings.append(f"以下組合因某關沒有該類馬而注數為 0，已略過：{', '.join(impossible)}。")

    required_codes = [p.code for p in required]
    theoretical_bets = sum(p.bets for p in required)
    theoretical_amount = theoretical_bets * SIXUP_UNIT_LOW

    # 逐項購買：每個需要組合各買一張票（六環彩分級單位）
    naive_tickets: List[SixUpTicket] = []
    for p in required:
        legs = tuple(
            tuple(a_legs[i]) if ch == "A" else tuple(b_legs[i])
            for i, ch in enumerate(p.code)
        )
        unit = sixup_unit(p.bets)
        naive_tickets.append(SixUpTicket(
            choices=tuple(p.code), legs=legs, covers=(p.code,),
            bets=p.bets, unit=unit, amount=p.bets * unit))
    naive_amount = sum(t.amount for t in naive_tickets)

    # 整數規劃求最優合併買法（729 張候選票，MILP；失敗時用貪心後備）
    candidates = _sixup_candidate_tickets(a_legs, b_legs, required_codes)
    milp_sol = _solve_set_cover_milp(required_codes, candidates)
    if milp_sol is not None:
        milp_cost, milp_tickets = milp_sol
        tickets, actual_amount, solver = (
            milp_tickets, milp_cost, "整數規劃 MILP（HiGHS）精確最優解")
    else:
        greedy_cost, greedy_tickets = _solve_set_cover_greedy(required_codes, candidates)
        tickets, actual_amount, solver = (
            greedy_tickets, greedy_cost,
            "貪心近似解（MILP 不可用，未必最優）")
        warnings.append("整數規劃求解器未能使用，已改用貪心近似解，金額未必是最低。")

    tickets = sorted(tickets, key=lambda t: (-t.bets, t.label()))
    actual_bets = sum(t.bets for t in tickets)

    # 合併彩票順帶覆蓋的非要求組合（書 p.301-302：合併會重複／順帶包括其他組合）
    all_codes = {p.code for p in patterns}
    covered_extra = set()
    for t in tickets:
        for chars in itertools.product("AB", repeat=SIXUP_LEGS):
            code = "".join(chars)
            if code in required_codes:
                continue
            if all((t.choices[i] in ("AB", ch)) for i, ch in enumerate(code)):
                covered_extra.add(code)
    extra_patterns = tuple(sorted(covered_extra))
    if extra_patterns:
        warnings.append(
            f"合併彩票順帶覆蓋了 {len(extra_patterns)} 個非要求組合"
            f"（如 {', '.join(extra_patterns[:3])} 等），"
            f"重複／額外注數共 {actual_bets - theoretical_bets} 注；"
            "這是書中 p.301-302 所述合併買法的已知取捨，"
            "所有要求組合均已覆蓋，沒有遺漏。")

    return SixUpResult(
        patterns=patterns, min_a=min_a,
        theoretical_bets=theoretical_bets,
        theoretical_amount=theoretical_amount,
        naive_amount=naive_amount, naive_tickets=naive_tickets,
        tickets=tickets, actual_bets=actual_bets,
        actual_amount=actual_amount,
        duplicated_bets=actual_bets - theoretical_bets,
        extra_patterns=extra_patterns, solver=solver, warnings=warnings)


def enumerate_sixup_bets(ticket: SixUpTicket) -> List[Tuple[int, ...]]:
    """列出某張六環彩彩票的每一注（六關馬號）。"""
    return list(itertools.product(*ticket.legs))


# ---------------------------------------------------------------------------
# 書中例子（驗證用預設）
# ---------------------------------------------------------------------------
def book_example_triple_1a():
    """書 p.277-281：頭關 2A5B、次關 2A4B、尾關 1A3B，買 1A。
    預期：108 注，理論 $540；逐項 $710；最優 $540。"""
    a = [[1, 2], [1, 2], [1]]
    b = [[3, 4, 5, 6, 7], [3, 4, 5, 6], [2, 3, 4]]
    return a, b, 1


def book_example_triple_2a():
    """書 p.274：每關 2A5B，買 2A。預期：68 注，$340。"""
    a = [[1, 2], [1, 2], [1, 2]]
    b = [[3, 4, 5, 6, 7], [3, 4, 5, 6, 7], [3, 4, 5, 6, 7]]
    return a, b, 2


def book_example_triple_t_pad():
    """三T 加注示範：頭關 1A3B、次關 1A3B、尾關 2A2B，買 1A。
    原覆蓋 3x3x4=36 注，$10 共 $360；放寬兩關至 0A 成 64 注，$2 共 $128。"""
    a = [[1], [1], [1, 2]]
    b = [[2, 3, 4], [2, 3, 4], [3, 4]]
    return a, b, 1


def book_example_sixup_9_3():
    """書 p.302-305「9.3 六環彩 3A 投注」：六關分別 1A2B、1A3B、1A4B、
    1A5B、1A6B、1A7B，買 3A。預期：理論 1988 注、$3,976；
    逐項購買 $5,646；書中程式做到 $3,976（= 理論下限）。"""
    a = [[1] for _ in range(6)]
    b = [[2, 3], [2, 3, 4], [2, 3, 4, 5], [2, 3, 4, 5, 6],
         [2, 3, 4, 5, 6, 7], [2, 3, 4, 5, 6, 7, 8]]
    return a, b, 3


def book_example_sixup_9_3b():
    """書 p.307-308：六關 B 馬數目分別 2、2、3、3、4、4（每關 1A），買 3A。
    預期：理論 668 注、$1,336；書中「Every Combo Bet 1」$2,388，
    「Lowest $3C」再手動調整後 $2,252（書中明言未必最低）。"""
    a = [[1] for _ in range(6)]
    b = [[2, 3], [2, 3], [2, 3, 4], [2, 3, 4], [2, 3, 4, 5], [2, 3, 4, 5]]
    return a, b, 3


def book_example_sixup_1a3b_3a():
    """書 p.299-301：每關 1A3B，買 3A。預期：理論 694 注、$1,388；
    逐項購買 $3,700（27 注票買 $4、9 注票買 $10）。"""
    a = [[1] for _ in range(6)]
    b = [[2, 3, 4] for _ in range(6)]
    return a, b, 3


def book_example_sixup_1a3b_2a():
    """書 p.299：每關 1A3B，買 2A（「2A 策略」）。預期：理論 1909 注、$3,818。"""
    a = [[1] for _ in range(6)]
    b = [[2, 3, 4] for _ in range(6)]
    return a, b, 2


# 書中三T原例（p.319，組合包層 A/B，非馬匹層，僅作對照，不參與本程式計算）
BOOK_TRIPLE_T_P319 = {
    "出處": "《計得精彩》第九章 p.319",
    "主力組合 A": "1 拖 2、3、4、5、6、7，共 15 注",
    "配腳組合 B": "「2、3、4、5、6 複式」10 注；「1、2 拖 8-12」5 注；"
                 "「1、3 拖 8-12」5 注；「1、4 拖 8-12」5 注；「2、3 拖 7-12」6 注",
    "要求": "起碼中兩場主力組合（即買 AAA、AAB、ABA、BAA）",
    "總注數": 24300,
    "總金額": 48600,
    "單位": "$2（一張票滿 50 注）",
}
