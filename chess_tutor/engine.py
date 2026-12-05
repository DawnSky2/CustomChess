"""
engine.py — 기물 가치 계산, 판 평가, 탐색

- 기물 가치: 기대 기동력(다른 칸에 확률 p로 기물이 있을 때 공격하는 칸 수의 평균)에
  표준 기물 가치(N 3, B 3.25, R 5, Q 9)를 최소제곱법으로 맞춘 직선을 적용
- 평가: 재료 + 공격하는 칸 수 + 폰 전진 - 안 나온 가벼운 기물 (1/100점 단위 정수)
- 탐색: 네가맥스 알파베타 + 정지 탐색, 전치표, 수 순서(전치표 수·잡기·승진·킬러·히스토리),
  PVS, 반복 심화, 널 무브 가지치기, 늦은 수 줄이기(LMR), 시간 제한
"""
import time

import numpy as np

from chess_tutor.board import Z_EP, Z_TURN, other

MATE = 1000.0
STANDARD_VALUES = {'N': 3.0, 'B': 3.25, 'R': 5.0, 'Q': 9.0}
EXACT, LOWER, UPPER = 0, 1, 2


def mobility(t, p=0.0):
    """다른 칸에 확률 p로 기물이 있을 때, 기물 t가 공격하는 칸 수의 기댓값 (64칸 평균)"""
    total = 0.0
    for s in range(64):
        x0, y0 = s % 8, s // 8
        reach = {}
        for pat in t.patterns:
            if pat.first or pat.mode == 'move':           # 공격에 쓰이지 않는 패턴 제외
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
    """표준 기물로 가치 = a × 기동력 + b 를 최소제곱법으로 맞춤 → ((a, b), 오차 제곱합)"""
    ref = [k for k in STANDARD_VALUES if k in mob]
    A = np.array([[mob[k], 1.0] for k in ref])
    y = np.array([STANDARD_VALUES[k] for k in ref])
    coef = np.linalg.lstsq(A, y, rcond=None)[0]
    return coef, float(((A @ coef - y) ** 2).sum())


_VALUES_CACHE = {}


def piece_values(types):
    """→ ({글자: 가치}, {글자: 기동력}, (a, b, p)). 같은 기물 구성은 한 번만 계산"""
    key = tuple((k, tuple(t.patterns), t.royal, t.pawn) for k, t in sorted(types.items()))
    if key not in _VALUES_CACHE:
        _VALUES_CACHE[key] = _piece_values(types)
    values, mob, line = _VALUES_CACHE[key]
    return dict(values), dict(mob), line


def _piece_values(types):
    best = None
    for p in np.arange(0.0, 0.61, 0.05):                  # 오차가 가장 작은 p 찾기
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


class Timeout(Exception):
    pass


class Engine:
    def __init__(self, types, depth=2, q_depth=4, time_limit=None, prune=True):
        self.types = types
        self.values, self.mobility, self.line = piece_values(types)
        self.cvalues = {k: round(v * 100) for k, v in self.values.items()}   # 1/100점 단위
        self.minor = {k for k, t in types.items()                          # 일찍 꺼내야 하는 기물
                      if not (t.royal or t.pawn or t.castle_partner) and self.cvalues[k] < 600}
        self.depth = depth              # 최대 깊이
        self.q_depth = q_depth          # 정지 탐색 깊이
        self.time_limit = time_limit    # best_move() 시간 제한(초)
        self.prune = prune              # 널 무브·LMR 사용 여부
        self.deadline = None
        self.nodes = 0
        self.reached = 0                # 마지막 best_move()가 끝낸 깊이
        self.tt = {}
        self.killers = {}
        self.hist = {}

    # -- 평가 -------------------------------------------------------------------
    def material(self, b, color):
        return sum(self.cvalues[b.sq[s].kind] for s in b.where[color]) / 100

    def evaluate(self, b):
        """둘 차례인 쪽 기준 점수"""
        sq, types, cv, minor = b.sq, self.types, self.cvalues, self.minor
        total = 0
        for color, sign in ((b.turn, 1), (other(b.turn), -1)):
            side = 0
            home = 0 if color == 'w' else 7
            for s in b.where[color]:
                p = sq[s]
                t = types[p.kind]
                side += cv[p.kind]                                  # 재료
                if p.kind in minor and not p.moved and s // 8 == home:
                    side -= 15                                      # 안 나온 기물
                if not t.royal:
                    side += 3 * b.attack_count(s)                   # 공격하는 칸 수
                if t.pawn:
                    rank = s // 8 if color == 'w' else 7 - s // 8
                    if rank > 1:
                        side += 5 * (rank - 1)                      # 폰 전진
            total += sign * side
        return total / 100

    # -- 수 만들기·순서 -----------------------------------------------------------
    def order(self, b, moves, tt_move=None, ply=0):
        """전치표 수 → 잡기(비싼 기물을 싼 기물로) → 승진 → 킬러 → 히스토리 순"""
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
        """킹 안전을 확인하지 않은 수 목록 (탐색에서 두어 보고 확인)"""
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

    # -- 널 무브 ------------------------------------------------------------------
    def push_null(self, b):
        """차례만 넘기기"""
        undo = (b.ep, b.ep_victim, b.key, b.halfmove)
        if b.ep_capturable():
            b.key ^= Z_EP[b.ep]
        b.ep = b.ep_victim = None
        b.turn = other(b.turn)
        b.key ^= Z_TURN
        b.halfmove = 0                                    # 넘기기 전 국면과 반복으로 엮이지 않게
        b.keys.append(b.key)
        return undo

    def pop_null(self, b, undo):
        b.keys.pop()
        b.turn = other(b.turn)
        b.ep, b.ep_victim, b.key, b.halfmove = undo

    def can_null(self, b):
        """킹·폰 말고 다른 기물이 있을 때만 (추크츠방 위험)"""
        types, sq = self.types, b.sq
        return any(not types[sq[s].kind].royal and not types[sq[s].kind].pawn for s in b.where[b.turn])

    # -- 탐색 -------------------------------------------------------------------
    def quiesce(self, b, alpha, beta, qd, ply=0):
        """잡는 수만 더 따라가기"""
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
        """→ (점수, 최선의 수순). pv=False는 좁은 창 탐색"""
        self.nodes += 1
        if self.deadline is not None and not (self.nodes & 1023) and time.perf_counter() > self.deadline:
            raise Timeout
        if ply > 0 and (b.halfmove >= 100 or b.key in b.keys[-b.halfmove - 1:-1]):
            return 0.0, []                                # 50수·반복 무승부

        entry = self.tt.get(b.key)                        # 전치표
        tt_move = None
        if entry is not None:
            e_depth, flag, e_score, tt_move = entry
            if not pv and e_depth >= depth:
                e_score = from_tt(e_score, ply)
                if flag == EXACT or (flag == LOWER and e_score >= beta) or (flag == UPPER and e_score <= alpha):
                    return e_score, ([tt_move] if tt_move else [])

        if depth <= 0:
            if b.in_check() and not self.has_legal_move(b):
                return -MATE + ply, []
            return self.quiesce(b, alpha, beta, self.q_depth, ply)

        alpha0 = alpha
        mover = b.turn
        checked = b.in_check()
        if (self.prune and not pv and not checked and ply > 0 and depth >= 3 and abs(beta) < MATE - 100
                and self.can_null(b) and self.evaluate(b) >= beta):
            undo = self.push_null(b)                      # 널 무브 가지치기
            score, _ = self.negamax(b, depth - 1 - (3 if depth >= 6 else 2), -beta, -beta + 1e-6, ply + 1, False)
            self.pop_null(b, undo)
            if -score >= beta:
                return beta, []

        best, best_line, best_move = -2 * MATE, [], None
        legal = 0
        killers = self.killers.get(ply, ())
        for m in self.order(b, self.gen(b), tt_move, ply):
            quiet = b.sq[m.to] is None and m.flag != 'ep' and not m.promo
            b.push(m)
            if b.in_check(mover):
                b.pop()
                continue
            legal += 1
            if legal == 1:                                # 첫 수: 넓은 창
                score, line = self.negamax(b, depth - 1, -beta, -alpha, ply + 1, pv)
                score = -score
            else:
                score = None
                if (self.prune and depth >= 3 and legal > 3 and quiet and not checked
                        and m not in killers and not b.in_check()):
                    score, line = self.negamax(b, depth - 2, -alpha - 1e-6, -alpha, ply + 1, False)   # LMR
                    score = -score
                    if score > alpha:
                        score = None                      # 좋아 보이면 제대로 다시
                if score is None:                         # PVS: 좁은 창, 나으면 넓은 창으로 다시
                    score, line = self.negamax(b, depth - 1, -alpha - 1e-6, -alpha, ply + 1, False)
                    score = -score
                    if pv and alpha < score < beta:
                        score, line = self.negamax(b, depth - 1, -beta, -alpha, ply + 1, True)
                        score = -score
            b.pop()
            if score > best:
                best, best_line, best_move = score, [m] + line, m
            if score > alpha:
                alpha = score
            if alpha >= beta:
                if b.sq[m.to] is None and m.flag != 'ep':  # 킬러·히스토리 기록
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
        """탐색 기록 비우기 (같은 국면은 같은 결과)"""
        self.tt.clear()
        self.killers.clear()
        self.hist.clear()
        self.nodes = 0

    def best_move(self, b, depth=None):
        """반복 심화로 최선의 수 → (수, 점수, 수순). 수가 없으면 수는 None"""
        self.reset()
        start = time.perf_counter()
        result = (None, 0.0, [])
        self.reached = 0
        for d in range(1, (depth or self.depth) + 1):
            self.deadline = start + self.time_limit if (self.time_limit and d > 2) else None
            history = len(b.history)
            try:
                score, line = self.negamax(b, d, -2 * MATE, 2 * MATE)
            except Timeout:
                while len(b.history) > history:           # 시간 초과: 두어 본 수 되돌리기
                    b.pop()
                break
            finally:
                self.deadline = None
            result = (line[0] if line else None, score, line)
            self.reached = d
            if abs(score) >= MATE - 100:                   # 체크메이트를 찾으면 멈춤
                break
            if self.time_limit and time.perf_counter() - start > self.time_limit * 0.4:
                break                                     # 다음 깊이는 시간 안에 못 끝냄
        return result

    def score_move(self, b, m, depth=None):
        """수 m 하나의 점수와 그 뒤 수순 (best_move 직후에 부르면 전치표를 이어 씀)"""
        b.push(m)
        score, line = self.negamax(b, (depth or self.reached or self.depth) - 1, -2 * MATE, 2 * MATE, 1)
        b.pop()
        return -score, line


def to_tt(score, ply):
    """체크메이트 점수를 '이 국면부터 몇 수'로 바꿔 저장"""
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
    """체크메이트 점수면 내 수 기준 몇 수 뒤인지, 아니면 None"""
    if abs(score) < MATE - 100:
        return None
    plies = MATE - abs(score)
    return int((plies + 1) // 2)


def side_name(color):
    return '백' if color == 'w' else '흑'
