"""
engine.py — 수 평가와 탐색 (미니맥스 + 알파베타 가지치기)

1. 기물 가치를 자동으로 정한다 (커스텀 기물도)
   기대 기동력 = 판의 다른 칸마다 확률 p로 기물이 놓여 있을 때, 그 기물이 공격할 수 있는 칸 수의 기댓값
       (64칸 평균. 뛰는 기물은 막히지 않으므로 그대로, 미끄러지는 기물은 k번째 칸까지 갈 확률 (1-p)^(k-1))
       빈 판(p=0)으로 재면 비숍(8.75칸)이 나이트(5.25칸)보다 훨씬 비싸게 나오는데,
       실제 게임 판은 붐벼서 미끄러지는 기물이 자주 막힌다 → p로 그 효과를 넣는다.
   표준 기물의 알려진 가치(나이트 3, 비숍 3.25, 룩 5, 퀸 9)에 맞춰
       가치 = a × 기대 기동력 + b
   의 a, b를 최소제곱법(numpy.linalg.lstsq)으로 구한다. p는 0~0.6에서 오차가 가장 작은 값을 고른다 (약 0.3).
   처음 보는 커스텀 기물도 같은 직선으로 가치를 매긴다.
   폰은 1, 킹(royal)은 잡히면 지므로 재료 점수에 넣지 않고 체크메이트 점수로 다룬다.

2. 판 평가 (지금 둘 차례인 쪽 기준, 단위: 폰 1개 = 1점)
   재료 점수 차이 + 0.03 × (공격하는 칸 수 차이) + 폰 전진 보너스

3. 탐색: 네가맥스(negamax) 형태의 미니맥스 + 알파베타 가지치기
   - 내 점수 = max over 내 수 ( - 상대 점수 )
   - 이미 찾은 수보다 나쁠 게 확실한 가지는 더 보지 않음 (alpha ≥ beta)
   - 깊이가 끝나도 잡는 수가 남아 있으면 잡기만 더 따라감 (정지 탐색, quiescence)
     → "한 수 더 보면 공짜로 잡히는" 상황을 놓치지 않기 위해 (강사 설명에 중요)

   빠르게 하는 방법 (같은 결과를 더 적은 노드로)
   - 수 순서: 좋은 수를 먼저 볼수록 가지치기가 많이 된다
       ① 전치표에 저장된 이 국면의 최선의 수  ② 잡는 수 (비싼 기물을 싼 기물로 잡는 수 먼저)  ③ 승진
       ④ 킬러 수: 같은 깊이의 다른 가지에서 가지치기를 일으킨 조용한 수  ⑤ 히스토리: 지금까지 자주 좋았던 수
   - 전치표(transposition table): 국면 해시 → (깊이, 점수, 점수 종류, 최선의 수)
       다른 순서로 같은 국면에 오면 다시 계산하지 않는다
   - 반복 심화(iterative deepening): 깊이 1, 2, 3...으로 늘려 가며 탐색. 앞 깊이의 결과가 다음 깊이의 수 순서가 됨
   - PVS(principal variation search): 첫 수(가장 좋을 것 같은 수)만 넓은 창으로, 나머지는 "첫 수보다 나은가?"만
       좁은 창으로 확인하고, 낫다고 나오면 그때 다시 넓게 계산
   - 수를 미리 전부 검사하지 않고(둘 수 있는지 = 두어 보고 킹이 공격받는지), 탐색하면서 한 번만 검사
   - 탐색 중 같은 국면이 다시 나오거나 50수 규칙에 걸리면 무승부(0점)로 본다
"""
import numpy as np

from chess_tutor.board import other

MATE = 1000.0
STANDARD_VALUES = {'N': 3.0, 'B': 3.25, 'R': 5.0, 'Q': 9.0}


def mobility(t, p=0.0):
    """판의 다른 칸에 확률 p로 기물이 있을 때, 그 기물이 공격하는 칸 수의 기댓값 (64칸 평균)"""
    total = 0.0
    for s in range(64):
        x0, y0 = s % 8, s // 8
        reach = {}
        for pat in t.patterns:
            if pat.first or pat.mode == 'move':           # 처음만 쓰는 수, 이동만 하는 수는 빼고
                continue
            x, y, prob = x0, y0, 1.0
            for _ in range(pat.range):
                x, y = x + pat.dx, y + pat.dy
                if not (0 <= x < 8 and 0 <= y < 8):
                    break
                reach[y * 8 + x] = max(reach.get(y * 8 + x, 0.0), prob)
                if pat.kind == 'slide':
                    prob *= 1 - p                          # 다음 칸까지 가려면 이 칸이 비어 있어야 함
        total += sum(reach.values())
    return total / 64


def fit_line(mob):
    ref = [k for k in STANDARD_VALUES if k in mob]
    A = np.array([[mob[k], 1.0] for k in ref])
    y = np.array([STANDARD_VALUES[k] for k in ref])
    coef = np.linalg.lstsq(A, y, rcond=None)[0]
    return coef, float(((A @ coef - y) ** 2).sum())


_VALUES_CACHE = {}


def piece_values(types):
    """{글자: 가치}. 표준 기물로 직선을 맞추고 나머지에 적용
    (같은 기물 구성이면 다시 계산하지 않음: 봇·강사 엔진이 같은 값을 씀)"""
    key = tuple((k, tuple(t.patterns), t.royal, t.pawn) for k, t in sorted(types.items()))
    if key not in _VALUES_CACHE:
        _VALUES_CACHE[key] = _piece_values(types)
    values, mob, line = _VALUES_CACHE[key]
    return dict(values), dict(mob), line


def _piece_values(types):
    best = None
    for p in np.arange(0.0, 0.61, 0.05):
        mob = {k: mobility(t, p) for k, t in types.items()}
        coef, err = fit_line(mob)
        if best is None or err < best[0]:
            best = (err, p, mob, coef)
    _, p, mob, (a, b) = best
    values = {}
    for k, t in types.items():
        if t.royal:
            values[k] = 0.0
        elif t.pawn:
            values[k] = 1.0
        else:
            values[k] = float(round(max(0.5, a * mob[k] + b), 2))
    return values, mob, (float(a), float(b), float(p))


EXACT, LOWER, UPPER = 0, 1, 2


class Engine:
    def __init__(self, types, depth=2, q_depth=4):
        self.types = types
        self.values, self.mobility, self.line = piece_values(types)
        self.cvalues = {k: round(v * 100) for k, v in self.values.items()}   # 1/100점 단위 정수 (평가는 정수로 더함)
        self.depth = depth              # analyze()의 기본 깊이, best_move()의 최소 깊이
        self.q_depth = q_depth
        self.tt = {}
        self.killers = {}
        self.hist = {}

    # -- 평가 -------------------------------------------------------------------
    def material(self, b, color):
        return sum(self.cvalues[b.sq[s].kind] for s in b.where[color]) / 100

    def evaluate(self, b):
        """둘 차례인 쪽 기준 점수: 재료 + 0.03 × 공격하는 칸 수 + 0.05 × 폰 전진 칸
        1/100점 단위 정수로 더한다: 더하는 순서와 상관없이 항상 정확히 같은 값 (소수 오차 없음)"""
        sq, types, cv = b.sq, self.types, self.cvalues
        total = 0
        for color, sign in ((b.turn, 1), (other(b.turn), -1)):
            side = 0
            for s in b.where[color]:
                p = sq[s]
                t = types[p.kind]
                side += cv[p.kind]
                if not t.royal:
                    side += 3 * b.attack_count(s)
                if t.pawn:
                    rank = s // 8 if color == 'w' else 7 - s // 8
                    if rank > 1:
                        side += 5 * (rank - 1)
            total += sign * side
        return total / 100

    # -- 수 순서 -----------------------------------------------------------------
    def order(self, b, moves, tt_move=None, ply=0):
        values, sq = self.values, b.sq
        killers = self.killers.get(ply, ())

        def key(m):
            if m == tt_move:
                return -1e9
            victim = sq[b.ep_victim] if m.flag == 'ep' else sq[m.to]
            if victim is not None:
                return -(1e6 + values[victim.kind] * 10 - values[sq[m.frm].kind])
            if m.promo:
                return -9e5
            if m in killers:
                return -8e5
            return -self.hist.get((m.frm, m.to), 0)
        return sorted(moves, key=key)

    def gen(self, b, captures_only=False):
        """둘 수 있을지도 모르는 수 (킹 안전은 두어 보고 확인). 캐슬링은 이미 안전을 확인한 수"""
        moves = [m for s in sorted(b.where[b.turn]) for m in b.piece_moves(s, captures_only)]
        if not captures_only:
            moves += b.castling_moves(b.turn)
        return moves

    def has_legal_move(self, b):
        mover = b.turn
        for m in self.gen(b):
            b.push(m)
            ok = not b.in_check(mover)
            b.pop()
            if ok:
                return True
        return False

    # -- 탐색 -------------------------------------------------------------------
    def quiesce(self, b, alpha, beta, qd, ply=0):
        stand = self.evaluate(b)
        if stand >= beta:
            return stand, []
        alpha = max(alpha, stand)
        if qd == 0:
            return stand, []
        best_line = []
        mover = b.turn
        for m in self.order(b, self.gen(b, captures_only=True)):
            b.push(m)
            if b.in_check(mover):
                b.pop()
                continue
            score, line = self.quiesce(b, -beta, -alpha, qd - 1, ply + 1)
            score = -score
            b.pop()
            if score > alpha:
                alpha, best_line = score, [m] + line
                if alpha >= beta:
                    break
        return alpha, best_line

    def negamax(self, b, depth, alpha, beta, ply=0, pv=True):
        """(점수, 최선의 수순)  점수는 둘 차례인 쪽 기준. pv=False면 좁은 창 탐색(전치표로 바로 끝낼 수 있음)"""
        if ply > 0 and (b.halfmove >= 100 or b.key in b.keys[-b.halfmove - 1:-1]):
            return 0.0, []                                # 무승부 (50수, 같은 국면 반복: 되돌릴 수 없는 수 이후만 보면 됨)
        entry = self.tt.get(b.key)
        tt_move = None
        if entry is not None:
            e_depth, flag, e_score, tt_move = entry
            if not pv and e_depth >= depth:
                e_score = from_tt(e_score, ply)
                if flag == EXACT or (flag == LOWER and e_score >= beta) or (flag == UPPER and e_score <= alpha):
                    return e_score, ([tt_move] if tt_move else [])
        if depth <= 0:
            if b.in_check() and not self.has_legal_move(b):
                return -MATE + ply, []                    # 깊이 끝에서도 체크메이트는 놓치지 않음
            return self.quiesce(b, alpha, beta, self.q_depth, ply)
        alpha0 = alpha
        mover = b.turn
        best, best_line, best_move = -2 * MATE, [], None
        legal = 0
        for m in self.order(b, self.gen(b), tt_move, ply):
            b.push(m)
            if b.in_check(mover):
                b.pop()
                continue
            legal += 1
            if legal == 1 or not pv:
                score, line = self.negamax(b, depth - 1, -beta, -alpha, ply + 1, pv)
                score = -score
            else:
                score, line = self.negamax(b, depth - 1, -alpha - 1e-6, -alpha, ply + 1, False)
                score = -score
                if alpha < score < beta:                  # 첫 수보다 나음 → 넓은 창으로 다시
                    score, line = self.negamax(b, depth - 1, -beta, -alpha, ply + 1, True)
                    score = -score
            b.pop()
            if score > best:
                best, best_line, best_move = score, [m] + line, m
            if score > alpha:
                alpha = score
            if alpha >= beta:
                if b.sq[m.to] is None and m.flag != 'ep':  # 조용한 수가 가지치기 → 킬러, 히스토리
                    k = self.killers.setdefault(ply, [])
                    if m not in k:
                        k.insert(0, m)
                        del k[2:]
                    self.hist[(m.frm, m.to)] = self.hist.get((m.frm, m.to), 0) + depth * depth
                break
        if legal == 0:
            return (-MATE + ply if b.in_check() else 0.0), []
        flag = UPPER if best <= alpha0 else (LOWER if best >= beta else EXACT)
        self.tt[b.key] = (depth, flag, to_tt(best, ply), best_move)
        return best, best_line

    def reset(self):
        """탐색마다 새로 시작: 이전 탐색의 더 깊은 결과가 섞이면 같은 국면인데 점수가 달라질 수 있어서
        (강사 설명은 같은 국면이면 항상 같아야 함)"""
        self.tt.clear()
        self.killers.clear()
        self.hist.clear()

    def analyze(self, b, depth=None):
        """둘 수 있는 모든 수의 정확한 점수 (둘 차례인 쪽 기준), 좋은 순서
        → [(수, 점수, 그 뒤 최선의 수순), ...]  강사 설명에 씀 (수마다 넓은 창으로 계산해서 수순이 온전함)"""
        depth = depth or self.depth
        self.reset()
        for d in range(1, depth):                          # 얕은 깊이로 먼저 훑어 전치표·수 순서를 채움
            self.negamax(b, d, -2 * MATE, 2 * MATE)
        out = []
        for m in b.legal_moves():
            b.push(m)
            score, line = self.negamax(b, depth - 1, -2 * MATE, 2 * MATE, 1)
            b.pop()
            out.append((m, -score, line))
        out.sort(key=lambda x: -x[1])
        return out

    def best_move(self, b, depth=None):
        """반복 심화: 깊이 1, 2, ...로 늘려 가며 탐색 (앞 깊이의 결과가 전치표·킬러 수로 다음 깊이의 수 순서를 좋게 함)
        → (수, 점수, 수순)  둘 수 있는 수가 없으면 수는 None"""
        self.reset()
        result = (None, 0.0, [])
        for d in range(1, (depth or self.depth) + 1):
            score, line = self.negamax(b, d, -2 * MATE, 2 * MATE)
            result = (line[0] if line else None, score, line)
            if abs(score) >= MATE - 100:                   # 체크메이트를 찾았으면 더 볼 필요 없음
                break
        return result


def to_tt(score, ply):
    """체크메이트 점수는 '지금부터 몇 수'로 저장 (다른 깊이에서 같은 국면을 만나도 맞도록)"""
    if score >= MATE - 100:
        return score + ply
    if score <= -MATE + 100:
        return score - ply
    return score


def from_tt(score, ply):
    if score >= MATE - 100:
        return score - ply
    if score <= -MATE + 100:
        return score + ply
    return score


def mate_in(score):
    """체크메이트 점수면 몇 수(내 수 기준) 뒤인지, 아니면 None"""
    if abs(score) < MATE - 100:
        return None
    plies = MATE - abs(score)
    return int((plies + 1) // 2)


def side_name(color):
    return '백' if color == 'w' else '흑'


__all__ = ['Engine', 'piece_values', 'mate_in', 'side_name', 'other', 'MATE']
