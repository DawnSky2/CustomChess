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
   - 잡는 수부터 먼저 본다 (비싼 기물을 싼 기물로 잡는 수 먼저): 가지치기가 잘 되게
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


def piece_values(types):
    """{글자: 가치}. 표준 기물로 직선을 맞추고 나머지에 적용"""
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


class Engine:
    def __init__(self, types, depth=2, q_depth=4):
        self.types = types
        self.values, self.mobility, self.line = piece_values(types)
        self.depth = depth
        self.q_depth = q_depth
        self.nodes = 0

    # -- 평가 -------------------------------------------------------------------
    def material(self, b, color):
        return sum(self.values[p.kind] for p in b.sq if p and p.color == color)

    def evaluate(self, b):
        """둘 차례인 쪽 기준 점수"""
        score = 0.0
        for s, p in enumerate(b.sq):
            if p is None:
                continue
            sign = 1 if p.color == b.turn else -1
            v = self.values[p.kind]
            if not self.types[p.kind].royal:
                v += 0.03 * len(b.attacks(s))
            if self.types[p.kind].pawn:
                rank = s // 8 if p.color == 'w' else 7 - s // 8
                v += 0.05 * max(0, rank - 1)
            score += sign * v
        return score

    def order(self, b, moves):
        def key(m):
            victim = b.sq[m.to]
            gain = self.values[victim.kind] * 10 - self.values[b.sq[m.frm].kind] if victim else -100
            return -(gain + (8 if m.promo else 0))
        return sorted(moves, key=key)

    # -- 탐색 -------------------------------------------------------------------
    def quiesce(self, b, alpha, beta, qd):
        self.nodes += 1
        stand = self.evaluate(b)
        if stand >= beta:
            return stand, []
        alpha = max(alpha, stand)
        if qd == 0:
            return stand, []
        best_line = []
        caps = [m for s in range(64) if b.sq[s] and b.sq[s].color == b.turn
                for m in b.piece_moves(s, captures_only=True) if b.sq[m.to] is not None]
        for m in self.order(b, caps):
            mover = b.turn
            b.push(m)
            if b.in_check(mover):
                b.pop()
                continue
            score, line = self.quiesce(b, -beta, -alpha, qd - 1)
            score = -score
            b.pop()
            if score > alpha:
                alpha, best_line = score, [m] + line
                if alpha >= beta:
                    break
        return alpha, best_line

    def negamax(self, b, depth, alpha, beta, ply=0):
        """(점수, 최선의 수순)  점수는 둘 차례인 쪽 기준"""
        moves = b.legal_moves()
        if not moves:
            return (-MATE + ply if b.in_check() else 0.0), []
        if depth == 0:
            return self.quiesce(b, alpha, beta, self.q_depth)
        self.nodes += 1
        best, best_line = -2 * MATE, []
        for m in self.order(b, moves):
            b.push(m)
            score, line = self.negamax(b, depth - 1, -beta, -alpha, ply + 1)
            score = -score
            b.pop()
            if score > best:
                best, best_line = score, [m] + line
            alpha = max(alpha, score)
            if alpha >= beta:
                break
        return best, best_line

    def analyze(self, b, depth=None):
        """둘 수 있는 모든 수의 정확한 점수 (둘 차례인 쪽 기준), 좋은 순서
        → [(수, 점수, 그 뒤 최선의 수순), ...]  강사 설명에 씀"""
        depth = depth or self.depth
        out = []
        for m in b.legal_moves():
            b.push(m)
            score, line = self.negamax(b, depth - 1, -2 * MATE, 2 * MATE, 1)
            b.pop()
            out.append((m, -score, line))
        out.sort(key=lambda x: -x[1])
        return out

    def best_move(self, b, depth=None):
        self.nodes = 0
        score, line = self.negamax(b, depth or self.depth, -2 * MATE, 2 * MATE)
        return (line[0] if line else None), score, line


def mate_in(score):
    """체크메이트 점수면 몇 수(내 수 기준) 뒤인지, 아니면 None"""
    if abs(score) < MATE - 100:
        return None
    plies = MATE - abs(score)
    return int((plies + 1) // 2)


def side_name(color):
    return '백' if color == 'w' else '흑'


__all__ = ['Engine', 'piece_values', 'mate_in', 'side_name', 'other', 'MATE']
