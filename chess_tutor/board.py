"""
board.py — 체스판 상태와 규칙 (커스텀 기물 포함)

칸 번호: 0~63, 번호 = 줄(0=1번째 줄, 백 쪽) × 8 + 열(0=a)   예) e2 = 1*8 + 4 = 12
칸의 내용: None 또는 Piece(색 'w'/'b', 글자, 움직인 적 있는지)

규칙
    - 기물 움직임은 pieces.json의 패턴 (leap / slide, mode, first, sym)
    - 자기 royal 기물(킹)이 공격받는 상태로 끝나는 수는 둘 수 없음
    - 캐슬링: castle 기물(킹)과 castle_partner 기물(룩)이 둘 다 한 번도 안 움직였고, 같은 줄에 3칸 이상 떨어져 있고,
              사이가 비어 있고, 킹이 지금 체크가 아니고, 킹이 지나가는 칸·도착하는 칸이 공격받지 않으면
              → 킹이 상대 쪽으로 2칸, 상대 기물은 킹이 지나간 칸으로
    - 앙파상: pawn 기물이 처음 움직임(first)으로 2칸 이상 전진하면, 지나간 칸에 상대 pawn 기물이 '잡는 수'로 들어올 수 있음
              (바로 다음 수에서만). 그러면 2칸 전진한 기물이 잡힌다
    - 승진: pawn 기물이 마지막 줄에 닿으면 promote_to 중 하나
    - 게임 끝: 체크메이트 / 스테일메이트 / 50수 규칙 / 같은 국면 3번 / 기물 부족
        · 50수 규칙: 양쪽 합쳐 100수(각자 50수) 동안 잡기도, pawn 기물 이동도 없으면 무승부
        · 같은 국면 3번: 기물 배치·차례·캐슬링 가능 여부·앙파상 가능 칸이 같은 국면이 3번 나오면 무승부
        · 기물 부족: 킹만 / 킹 + 나이트 하나 / 킹 + 같은 색 칸의 비숍들만 남으면 무승부
          (커스텀 기물은 체크메이트할 수 있는지 미리 알 수 없어서 이 규칙에 넣지 않음)
      (킹은 양쪽에 하나씩 있다고 본다: 공식 배치와 배치 화면(maker.layout_problem)이 보장)

빠르게 만들기
    - 칸마다, 기물 종류·색마다 갈 수 있는 '줄(ray)'을 미리 계산해 둔다 (좌표 계산을 매번 하지 않음)
    - "이 칸이 공격받는가?"는 상대 기물 전체의 공격을 다 구하지 않고, 그 칸에서 거꾸로 줄을 따라가 본다
    - 색마다 기물이 있는 칸 목록을 유지한다 (64칸을 매번 훑지 않음)
    - 공격하는 칸 수 세기(엔진 평가에 씀): 줄끼리 겹치는 칸이 없는 기물은 집합을 만들지 않고 바로 센다
    - 국면 해시(Zobrist): 칸·기물마다 정해 둔 난수를 XOR한 값. 수를 둘 때 바뀐 부분만 다시 XOR해서 빠르게 갱신
      → 같은 국면 반복 판정, 엔진의 탐색 결과 저장(전치표)에 씀
"""
import random
from collections import namedtuple

from chess_tutor.korean import j_ro
from chess_tutor.pieces import load_pieces, load_variant

Piece = namedtuple('Piece', 'color kind moved')
Move = namedtuple('Move', 'frm to promo flag')
Move.__new__.__defaults__ = (None, None)        # flag: None / 'castle' / 'ep'

FILES = 'abcdefgh'
_rng = random.Random(20261205)
Z_TURN = _rng.getrandbits(64)
Z_EP = [_rng.getrandbits(64) for _ in range(64)]
_Z = {}


def zkey(s, p, matters):
    """칸 s에 기물 p가 있을 때의 난수 (처음 쓸 때 만들고 기억)
    '움직인 적 있는지'는 그게 둘 수 있는 수를 바꾸는 기물(캐슬링 기물, 처음에만 쓰는 수가 있는 기물)만 구분한다.
    (나이트가 g1→f3→g1로 돌아오면 같은 국면이어야 하므로)"""
    k = (s, p.color, p.kind, p.moved and p.kind in matters)
    if k not in _Z:
        _Z[k] = _rng.getrandbits(64)
    return _Z[k]


def sq_name(s):
    return FILES[s % 8] + str(s // 8 + 1)


def parse_sq(name):
    return (int(name[1]) - 1) * 8 + FILES.index(name[0])


def other(color):
    return 'b' if color == 'w' else 'w'


# ----------------------------------------------------------------------------
# 미리 계산하는 줄(ray)
# ----------------------------------------------------------------------------
_RAY_CACHE = {}


def build_rays(t, color):
    """[칸] → [(mode, first, slide여부, (칸들...)), ...]  앞(+y)은 색에 따라 뒤집힘"""
    key = ('fwd', tuple(t.patterns), color)          # 패턴 내용으로 기억 (id는 재사용될 수 있어서 쓰면 안 됨)
    if key in _RAY_CACHE:
        return _RAY_CACHE[key]
    fwd = 1 if color == 'w' else -1
    table = []
    for s in range(64):
        x0, y0 = s % 8, s // 8
        rays = []
        for pat in t.patterns:
            squares = []
            x, y = x0, y0
            for _ in range(pat.range):
                x, y = x + pat.dx, y + pat.dy * fwd
                if not (0 <= x < 8 and 0 <= y < 8):
                    break
                squares.append(y * 8 + x)
            if squares:
                rays.append((pat.mode, pat.first, pat.kind == 'slide', tuple(squares)))
        table.append(rays)
    _RAY_CACHE[key] = table
    return table


def build_reverse(t, color):
    """공격 판정용: [칸] → [(칸들...)]  '이 칸을 color의 t가 공격하려면 t가 어디에 있어야 하나'를 거꾸로 따라가는 줄
    (잡기가 가능한 패턴만, first 패턴은 처음 움직일 때만이라 따로 확인)"""
    key = ('rev', tuple(t.patterns), color)
    if key in _RAY_CACHE:
        return _RAY_CACHE[key]
    fwd = 1 if color == 'w' else -1
    table = []
    for s in range(64):
        x0, y0 = s % 8, s // 8
        rays = []
        for pat in t.patterns:
            if pat.mode == 'move':
                continue
            squares = []
            x, y = x0, y0
            for _ in range(pat.range):
                x, y = x - pat.dx, y - pat.dy * fwd
                if not (0 <= x < 8 and 0 <= y < 8):
                    break
                squares.append(y * 8 + x)
            if squares:
                rays.append((pat.first, tuple(squares)))
        table.append(rays)
    _RAY_CACHE[key] = table
    return table


def rays_disjoint(table):
    """모든 칸에서, 잡을 수 있는 줄끼리 겹치는 칸이 없는지 (그러면 공격하는 칸 수를 집합 없이 셀 수 있음)"""
    for rays in table:
        squares = [t for mode, first, slide, sqs in rays if mode != 'move' for t in sqs]
        if len(squares) != len(set(squares)):
            return False
    return True


class Board:
    def __init__(self, variant='standard', pieces=None):
        self.types = pieces or load_pieces()
        self.sq = [None] * 64
        self.turn = 'w'
        self.history = []          # (Move, 잡힌 기물, 움직이기 전 기물, 되돌릴 정보)
        self.ep = None             # 앙파상으로 들어갈 수 있는 칸 (없으면 None)
        self.ep_victim = None      # 앙파상으로 잡히는 기물의 칸
        self.halfmove = 0          # 50수 규칙: 마지막 잡기·pawn 이동 뒤 지난 수 (양쪽 합)
        v = load_variant(variant) if isinstance(variant, str) else variant
        self.variant_name = v.get('name', '')
        for r, row in enumerate(v.get('rows', [])):      # 위(8번째 줄)부터
            for f, ch in enumerate(row):
                if ch != '.':
                    color = 'w' if ch.isupper() else 'b'
                    self.sq[(7 - r) * 8 + f] = Piece(color, ch.upper(), False)
        self.setup()

    def setup(self):
        """칸 목록, 줄 표, 해시를 처음부터 만든다"""
        self.rays = {(k, c): build_rays(t, c) for k, t in self.types.items() for c in 'wb'}
        self.reverse = {(k, c): build_reverse(t, c) for k, t in self.types.items() for c in 'wb'}
        self.matters = {k for k, t in self.types.items()
                        if t.castle or t.castle_partner or any(pat.first for pat in t.patterns)}
        self.disjoint = {kc for kc, table in self.rays.items() if rays_disjoint(table)}
        self.where = {'w': set(), 'b': set()}
        for s, p in enumerate(self.sq):
            if p:
                self.where[p.color].add(s)
        self.key = self.compute_key()
        self.keys = [self.key]     # 지금까지 나온 국면 해시 (같은 국면 반복 판정)

    @classmethod
    def from_fen(cls, fen, pieces=None):
        """FEN 문자열로 판 만들기 (검사용). 캐슬링 권리는 '움직인 적 없음'으로 표시"""
        parts = fen.split()
        rows = []
        for row in parts[0].split('/'):
            rows.append(''.join('.' * int(c) if c.isdigit() else c for c in row))
        b = cls({'name': 'FEN', 'rows': rows}, pieces)
        b.turn = parts[1] if len(parts) > 1 else 'w'
        rights = parts[2] if len(parts) > 2 else '-'
        for s, p in enumerate(b.sq):
            if not p:
                continue
            t = b.types[p.kind]
            rank = s // 8
            moved = True
            if t.pawn:
                moved = rank != (1 if p.color == 'w' else 6)
            elif t.castle:
                moved = not any(ch in rights for ch in (('K', 'Q') if p.color == 'w' else ('k', 'q')))
            elif t.castle_partner:
                corner = {'K': 7, 'Q': 0, 'k': 63, 'q': 56}
                moved = not any(corner[ch] == s for ch in rights if ch in corner)
            b.sq[s] = Piece(p.color, p.kind, moved)
        if len(parts) > 3 and parts[3] != '-':
            b.ep = parse_sq(parts[3])
            b.ep_victim = b.ep + (-8 if b.turn == 'w' else 8)
        b.halfmove = int(parts[4]) if len(parts) > 4 else 0
        b.key = b.compute_key()                           # 차례·움직임 표시·앙파상이 바뀌었으니 다시
        b.keys = [b.key]
        return b

    def ep_capturable(self):
        """앙파상 칸이 있고, 지금 둘 차례인 쪽의 pawn 기물이 실제로 그 칸을 잡는 수로 들어갈 수 있는지
        (같은 국면 판정에는 실제로 앙파상을 할 수 있을 때만 앙파상 칸을 넣는다)"""
        if self.ep is None:
            return False
        for a in self.where[self.turn]:
            q = self.sq[a]
            if self.types[q.kind].pawn:
                for mode, first, slide, squares in self.rays[(q.kind, q.color)][a]:
                    if mode != 'move' and not (first and q.moved) and squares[0] == self.ep:
                        return True
        return False

    def compute_key(self):
        k = 0
        for s, p in enumerate(self.sq):
            if p:
                k ^= zkey(s, p, self.matters)
        if self.turn == 'b':
            k ^= Z_TURN
        if self.ep_capturable():
            k ^= Z_EP[self.ep]
        return k

    # -- 복사·표시 ----------------------------------------------------------------
    def copy(self):
        b = Board.__new__(Board)
        b.types, b.sq, b.turn, b.variant_name = self.types, self.sq[:], self.turn, self.variant_name
        b.history, b.keys = self.history[:], self.keys[:]
        b.ep, b.ep_victim, b.halfmove, b.key = self.ep, self.ep_victim, self.halfmove, self.key
        b.rays, b.reverse, b.matters, b.disjoint = self.rays, self.reverse, self.matters, self.disjoint
        b.where = {'w': set(self.where['w']), 'b': set(self.where['b'])}
        return b

    def piece_name(self, s):
        p = self.sq[s]
        return self.types[p.kind].name if p else ''

    def move_text(self, m):
        """'나이트 g1→f3' 같은 설명"""
        p = self.sq[m.frm]
        name = self.types[p.kind].name if p else '?'
        extra = ''
        if m.promo:
            extra = f' ({j_ro(self.types[m.promo].name)} 승진)'
        elif m.flag == 'castle':
            extra = ' (캐슬링)'
        elif m.flag == 'ep':
            extra = ' (앙파상)'
        return f'{name} {sq_name(m.frm)}→{sq_name(m.to)}{extra}'

    # -- 수 만들기 -----------------------------------------------------------------
    def targets(self, s, captures_only=False):
        """s의 기물이 갈 수 있는 칸 [(칸, 앙파상인지)] (자기 킹 안전은 아직 안 봄)"""
        p = self.sq[s]
        sq = self.sq
        out = []
        pawn = self.types[p.kind].pawn
        for mode, first, slide, squares in self.rays[(p.kind, p.color)][s]:
            if first and p.moved:
                continue
            if captures_only and mode == 'move':
                continue
            for t in squares:
                q = sq[t]
                if q is None:
                    if mode != 'capture' and not captures_only:
                        out.append((t, False))
                    elif mode != 'move' and pawn and t == self.ep and self.ep_victim is not None:
                        v = sq[self.ep_victim]
                        if v is not None and v.color != p.color:
                            out.append((t, True))
                    if not slide:
                        break
                    continue
                if q.color != p.color and mode != 'move':
                    out.append((t, False))
                break
        return out

    def piece_moves(self, s, captures_only=False):
        """s에 있는 기물이 갈 수 있는 수 (자기 킹이 공격받는지는 아직 안 봄, 캐슬링 제외)"""
        p = self.sq[s]
        t = self.types[p.kind]
        last = 7 if p.color == 'w' else 0
        moves = []
        seen = set()
        for to, ep in self.targets(s, captures_only):
            if to in seen:
                continue
            seen.add(to)
            if ep:
                moves.append(Move(s, to, None, 'ep'))
            elif t.pawn and to // 8 == last and t.promote_to:
                moves += [Move(s, to, k) for k in t.promote_to]
            else:
                moves.append(Move(s, to))
        return moves

    def attacks(self, s):
        """s의 기물이 공격하는 칸들 (잡을 수 있는 칸, 지금 비어 있어도 포함)"""
        p = self.sq[s]
        out = set()
        for mode, first, slide, squares in self.rays[(p.kind, p.color)][s]:
            if mode == 'move' or (first and p.moved):
                continue
            for t in squares:
                out.add(t)
                if self.sq[t] is not None:
                    break
        return out

    def attack_count(self, s):
        """len(attacks(s))와 같은 값. 줄끼리 겹치는 칸이 없는 기물은 집합 없이 바로 센다 (엔진 평가에서 아주 자주 부름)"""
        p = self.sq[s]
        if (p.kind, p.color) not in self.disjoint:
            return len(self.attacks(s))
        sq = self.sq
        n = 0
        for mode, first, slide, squares in self.rays[(p.kind, p.color)][s]:
            if mode == 'move' or (first and p.moved):
                continue
            for t in squares:
                n += 1
                if sq[t] is not None:
                    break
        return n

    def is_attacked(self, s, by):
        """s가 by 쪽에게 공격받는지: s에서 거꾸로 줄을 따라가서 처음 만나는 기물이 그 줄로 공격할 수 있는 by 기물인지"""
        sq = self.sq
        kinds = {sq[a].kind for a in self.where[by]}
        for k in kinds:
            for first, squares in self.reverse[(k, by)][s]:
                for t in squares:
                    q = sq[t]
                    if q is not None:
                        if q.color == by and q.kind == k and not (first and q.moved):
                            return True
                        break
        return False

    def in_check(self, color=None):
        color = color or self.turn
        types, sq, by = self.types, self.sq, other(color)
        return any(types[sq[s].kind].royal and self.is_attacked(s, by) for s in self.where[color])

    def castling_moves(self, color):
        out = []
        for k in self.where[color]:
            king = self.sq[k]
            if not self.types[king.kind].castle or king.moved:
                continue
            for step in (1, -1):
                x, partner = k % 8 + step, None
                while 0 <= x < 8:
                    q = self.sq[(k // 8) * 8 + x]
                    if q is not None:
                        if q.color == color and self.types[q.kind].castle_partner and not q.moved:
                            partner = (k // 8) * 8 + x
                        break
                    x += step
                if partner is None or abs(partner - k) < 3:
                    continue
                if self.is_attacked(k, other(color)) or self.is_attacked(k + step, other(color)) \
                        or self.is_attacked(k + 2 * step, other(color)):
                    continue
                out.append(Move(k, k + 2 * step, None, 'castle'))
        return out

    def pseudo_moves(self, color=None):
        color = color or self.turn
        return [m for s in sorted(self.where[color]) for m in self.piece_moves(s)]  # 칸 순서대로 (항상 같은 순서)

    def legal_moves(self, color=None):
        color = color or self.turn
        out = []
        for m in self.pseudo_moves(color):
            self.push(m)
            if not self.in_check(color):
                out.append(m)
            self.pop()
        return out + self.castling_moves(color)

    # -- 두기 / 무르기 --------------------------------------------------------------
    def _put(self, s, p):
        old = self.sq[s]
        if old is not None:
            self.key ^= zkey(s, old, self.matters)
            self.where[old.color].discard(s)
        self.sq[s] = p
        if p is not None:
            self.key ^= zkey(s, p, self.matters)
            self.where[p.color].add(s)

    def push(self, m):
        p = self.sq[m.frm]
        t = self.types[p.kind]
        undo = (self.ep, self.ep_victim, self.halfmove, self.key)
        if self.ep_capturable():
            self.key ^= Z_EP[self.ep]
        cap_sq = self.ep_victim if m.flag == 'ep' else m.to
        captured = self.sq[cap_sq]
        partner = None
        if captured is not None:
            self._put(cap_sq, None)
        self._put(m.frm, None)
        self._put(m.to, Piece(p.color, m.promo or p.kind, True))
        if m.flag == 'castle':
            step = 1 if m.to > m.frm else -1
            x = m.frm % 8 + step
            while True:                                   # 킹 쪽에서 바깥으로 가며 상대 기물 찾기
                s = (m.frm // 8) * 8 + x
                if self.sq[s] is not None and s != m.to:
                    partner = s
                    break
                x += step
            rp = self.sq[partner]
            self._put(partner, None)
            self._put(m.frm + step, Piece(rp.color, rp.kind, True))
        # 앙파상 가능 칸
        self.ep = self.ep_victim = None
        if t.pawn and not p.moved and abs(m.to // 8 - m.frm // 8) >= 2 and m.to % 8 == m.frm % 8:
            self.ep = m.to + (-8 if p.color == 'w' else 8)
            self.ep_victim = m.to
        self.halfmove = 0 if (captured is not None or t.pawn) else self.halfmove + 1
        self.turn = other(self.turn)
        self.key ^= Z_TURN
        if self.ep_capturable():
            self.key ^= Z_EP[self.ep]
        self.history.append((m, captured, p, (undo, cap_sq, partner)))
        self.keys.append(self.key)
        return captured

    def pop(self):
        m, captured, p, (undo, cap_sq, partner) = self.history.pop()
        self.keys.pop()
        if m.flag == 'castle':
            step = 1 if m.to > m.frm else -1
            rp = self.sq[m.frm + step]
            self._put(m.frm + step, None)
            self._put(partner, Piece(rp.color, rp.kind, False))
        self._put(m.to, None)
        self._put(m.frm, p)
        if captured is not None:
            self._put(cap_sq, captured)
        self.turn = other(self.turn)
        self.ep, self.ep_victim, self.halfmove, self.key = undo
        return m

    # -- 결과 ---------------------------------------------------------------------
    def repetitions(self):
        """지금 국면이 몇 번째로 나왔는지"""
        return self.keys.count(self.key)

    def insufficient_material(self):
        """킹만 / 킹 + 나이트 하나 / 킹 + 같은 색 칸의 비숍들만 남았는지 (표준 기물 N, B만 인정)"""
        others = [(s, self.sq[s].kind) for c in 'wb' for s in self.where[c] if not self.types[self.sq[s].kind].royal]
        if not others:
            return True
        if len(others) == 1 and others[0][1] in ('N', 'B'):
            return True
        if all(k == 'B' for _, k in others):
            return len({(s % 8 + s // 8) % 2 for s, _ in others}) == 1
        return False

    def outcome(self):
        """None(진행 중) 또는 (종류, 이긴 색 또는 None)
        종류: checkmate / stalemate / fifty_moves / repetition / insufficient"""
        if not self.legal_moves():
            return ('checkmate', other(self.turn)) if self.in_check() else ('stalemate', None)
        if self.halfmove >= 100:
            return ('fifty_moves', None)
        if self.repetitions() >= 3:
            return ('repetition', None)
        if self.insufficient_material():
            return ('insufficient', None)
        return None
