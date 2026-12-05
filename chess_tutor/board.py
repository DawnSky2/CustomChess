"""
board.py — 체스판 상태와 규칙 (커스텀 기물 포함)

칸 번호: 0~63 = 줄(0 = 1번째 줄) × 8 + 열(0 = a)
규칙: 기물 패턴대로 이동, 자기 킹을 공격받게 두는 수 금지, 캐슬링, 앙파상, 승진,
      체크메이트·스테일메이트·50수·3회 반복·기물 부족 무승부
"""
import random
from collections import namedtuple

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
    """칸 s의 기물 p에 대한 조브리스트 난수 (움직였는지는 matters에 든 기물만 구분)"""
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


# -- 미리 계산하는 줄(ray) -----------------------------------------------------
_RAY_CACHE = {}


def build_rays(t, color):
    """[칸] → [(mode, first, slide 여부, 칸들)]  흑은 위아래를 뒤집음"""
    key = ('fwd', tuple(t.patterns), color)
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
    """공격 판정용 역방향 줄: [칸] → [(first 여부, 칸들)]  (잡을 수 있는 패턴만)"""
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
    """잡을 수 있는 줄끼리 겹치는 칸이 없는지"""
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
        self.history = []          # (수, 잡힌 기물, 움직이기 전 기물, 되돌릴 정보)
        self.ep = None             # 앙파상 도착 칸
        self.ep_victim = None      # 앙파상으로 잡히는 칸
        self.halfmove = 0          # 50수 규칙 카운트
        v = load_variant(variant) if isinstance(variant, str) else variant
        self.variant_name = v.get('name', '')
        for r, row in enumerate(v.get('rows', [])):      # 8번째 줄부터
            for f, ch in enumerate(row):
                if ch != '.':
                    color = 'w' if ch.isupper() else 'b'
                    self.sq[(7 - r) * 8 + f] = Piece(color, ch.upper(), False)
        self.setup()

    def setup(self):
        """기물 칸 목록, 줄 표, 해시 만들기"""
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
        self.keys = [self.key]     # 지금까지 나온 국면 해시

    @classmethod
    def from_fen(cls, fen, pieces=None):
        """FEN으로 판 만들기 (검사용)"""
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
        b.key = b.compute_key()
        b.keys = [b.key]
        return b

    def ep_capturable(self):
        """둘 차례인 쪽이 실제로 앙파상을 할 수 있는지 (해시에 앙파상 칸을 넣을지)"""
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

    def letter(self, kind):
        """기보용 기물 글자: 표준 기물은 K Q R B N, 커스텀 기물은 이름(C1)"""
        return kind if kind in 'KQRBN' else self.types[kind].name

    def move_text(self, m):
        """표준 기보(SAN): Nf3, exd5, O-O, e8=Q, Qxf7#  (커스텀 기물: C1-e5, C1xe5)"""
        p = self.sq[m.frm]
        capture = self.sq[m.to] is not None or m.flag == 'ep'
        if m.flag == 'castle':
            text = 'O-O' if m.to % 8 > m.frm % 8 else 'O-O-O'
        elif self.types[p.kind].pawn:
            text = (FILES[m.frm % 8] + 'x' if capture else '') + sq_name(m.to)
            if m.promo:
                text += '=' + self.letter(m.promo)
        else:
            name = self.letter(p.kind)
            sep = 'x' if capture else ('-' if p.kind not in 'KQRBN' else '')    # C1e5처럼 붙지 않게
            text = name + self.disambiguation(m, p) + sep + sq_name(m.to)
        self.push(m)
        if self.in_check():
            text += '+' if self.legal_moves() else '#'
        self.pop()
        return text

    def disambiguation(self, m, p):
        """같은 종류 기물이 같은 칸으로 갈 수 있으면 출발 칸의 열/줄/칸 (Nbd2, R1e2, Qh4e1)"""
        if not any(self.sq[s].kind == p.kind for s in self.where[p.color] if s != m.frm):
            return ''
        others = [x.frm for x in self.legal_moves() if x.to == m.to and x.frm != m.frm and self.sq[x.frm].kind == p.kind]
        if not others:
            return ''
        if all(o % 8 != m.frm % 8 for o in others):
            return FILES[m.frm % 8]
        if all(o // 8 != m.frm // 8 for o in others):
            return str(m.frm // 8 + 1)
        return sq_name(m.frm)

    # -- 수 만들기 -----------------------------------------------------------------
    def targets(self, s, captures_only=False):
        """s의 기물이 갈 수 있는 칸 [(칸, 앙파상 여부)]"""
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
        """s의 기물의 수 (킹 안전 확인 전, 캐슬링 제외)"""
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
        """s의 기물이 공격하는 칸들"""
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
        """len(attacks(s))를 빠르게"""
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
        """s가 by 쪽에게 공격받는지 (s에서 역방향 줄을 따라감)"""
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
        return [m for s in sorted(self.where[color]) for m in self.piece_moves(s)]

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
            while True:                                   # 캐슬링 짝 기물 찾기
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
        """킹만 / 킹 + 나이트 하나 / 킹 + 같은 색 칸 비숍들만 남았는지"""
        others = [(s, self.sq[s].kind) for c in 'wb' for s in self.where[c] if not self.types[self.sq[s].kind].royal]
        if not others:
            return True
        if len(others) == 1 and others[0][1] in ('N', 'B'):
            return True
        if all(k == 'B' for _, k in others):
            return len({(s % 8 + s // 8) % 2 for s, _ in others}) == 1
        return False

    def outcome(self):
        """None(진행 중) 또는 (checkmate·stalemate·fifty_moves·repetition·insufficient, 이긴 색 또는 None)"""
        if not self.legal_moves():
            return ('checkmate', other(self.turn)) if self.in_check() else ('stalemate', None)
        if self.halfmove >= 100:
            return ('fifty_moves', None)
        if self.repetitions() >= 3:
            return ('repetition', None)
        if self.insufficient_material():
            return ('insufficient', None)
        return None
