"""
board.py — 체스판 상태와 규칙 (커스텀 기물 포함)

칸 번호: 0~63, 번호 = 줄(0=1번째 줄, 백 쪽) × 8 + 열(0=a)   예) e2 = 1*8 + 4 = 12
칸의 내용: None 또는 Piece(색 'w'/'b', 글자, 움직인 적 있는지)

규칙 (단순화)
    - 캐슬링, 앙파상, 50수 규칙, 같은 수 반복 무승부는 없음
    - 폰 승진: 마지막 줄에 닿으면 promote_to 중 하나 (사람은 선택, 엔진은 모두 고려)
    - 자기 royal 기물(킹)이 공격받는 상태로 끝나는 수는 둘 수 없음
    - 둘 수 있는 수가 없을 때: 체크면 체크메이트(패배), 아니면 스테일메이트(무승부)
"""
from collections import namedtuple

from chess_tutor.pieces import load_pieces, load_variant

Piece = namedtuple('Piece', 'color kind moved')
Move = namedtuple('Move', 'frm to promo')
Move.__new__.__defaults__ = (None,)

FILES = 'abcdefgh'


def sq_name(s):
    return FILES[s % 8] + str(s // 8 + 1)


def parse_sq(name):
    return (int(name[1]) - 1) * 8 + FILES.index(name[0])


def ro(word):
    """조사 (으)로"""
    ch = word[-1]
    if '가' <= ch <= '힣':
        b = (ord(ch) - ord('가')) % 28
        return word + ('로' if b in (0, 8) else '으로')
    return word + '로'


def other(color):
    return 'b' if color == 'w' else 'w'


class Board:
    def __init__(self, variant='standard', pieces=None):
        self.types = pieces or load_pieces()
        self.sq = [None] * 64
        self.turn = 'w'
        self.history = []          # (Move, 잡힌 기물, 움직이기 전 기물)
        v = load_variant(variant) if isinstance(variant, str) else variant
        self.variant_name = v.get('name', '')
        for r, row in enumerate(v['rows']):              # 위(8번째 줄)부터
            for f, ch in enumerate(row):
                if ch != '.':
                    color = 'w' if ch.isupper() else 'b'
                    self.sq[(7 - r) * 8 + f] = Piece(color, ch.upper(), False)

    # -- 복사·표시 ----------------------------------------------------------------
    def copy(self):
        b = Board.__new__(Board)
        b.types, b.sq, b.turn, b.history, b.variant_name = self.types, self.sq[:], self.turn, self.history[:], self.variant_name
        return b

    def piece_name(self, s):
        p = self.sq[s]
        return self.types[p.kind].name if p else ''

    def move_text(self, m):
        """'나이트 g1→f3' 같은 설명"""
        p = self.sq[m.frm]
        name = self.types[p.kind].name if p else '?'
        promo = f' ({ro(self.types[m.promo].name)} 승진)' if m.promo else ''
        return f'{name} {sq_name(m.frm)}→{sq_name(m.to)}{promo}'

    def __str__(self):
        rows = []
        for r in range(7, -1, -1):
            row = ''
            for f in range(8):
                p = self.sq[r * 8 + f]
                row += '.' if p is None else (p.kind if p.color == 'w' else p.kind.lower())
            rows.append(row)
        return '\n'.join(rows)

    # -- 수 만들기 -----------------------------------------------------------------
    def piece_moves(self, s, captures_only=False):
        """s에 있는 기물이 갈 수 있는 수 (자기 킹이 공격받는지는 아직 안 봄)"""
        p = self.sq[s]
        t = self.types[p.kind]
        fwd = 1 if p.color == 'w' else -1
        x0, y0 = s % 8, s // 8
        out = []
        for pat in t.patterns:
            if pat.first and p.moved:
                continue
            if captures_only and pat.mode == 'move':
                continue
            x, y = x0, y0
            for _ in range(pat.range):
                x, y = x + pat.dx, y + pat.dy * fwd
                if not (0 <= x < 8 and 0 <= y < 8):
                    break
                tgt = self.sq[y * 8 + x]
                if tgt is None:
                    if pat.mode != 'capture' and not captures_only:
                        out.append(y * 8 + x)
                elif tgt.color != p.color:
                    if pat.mode != 'move':
                        out.append(y * 8 + x)
                    break
                else:
                    break
        moves = []
        last = 7 if p.color == 'w' else 0
        for to in dict.fromkeys(out):
            if t.pawn and to // 8 == last and t.promote_to:
                moves += [Move(s, to, k) for k in t.promote_to]
            else:
                moves.append(Move(s, to))
        return moves

    def attacks(self, s):
        """s의 기물이 공격하는 칸들 (잡을 수 있는 칸, 지금 비어 있어도 포함)"""
        p = self.sq[s]
        t = self.types[p.kind]
        fwd = 1 if p.color == 'w' else -1
        x0, y0 = s % 8, s // 8
        out = set()
        for pat in t.patterns:
            if pat.mode == 'move' or (pat.first and p.moved):
                continue
            x, y = x0, y0
            for _ in range(pat.range):
                x, y = x + pat.dx, y + pat.dy * fwd
                if not (0 <= x < 8 and 0 <= y < 8):
                    break
                out.add(y * 8 + x)
                if self.sq[y * 8 + x] is not None:
                    break
        return out

    def attackers(self, s, color):
        """color 쪽 기물 중 s를 공격하는 기물들의 칸"""
        return [a for a in range(64) if self.sq[a] and self.sq[a].color == color and s in self.attacks(a)]

    def is_attacked(self, s, by):
        return any(self.sq[a] and self.sq[a].color == by and s in self.attacks(a) for a in range(64))

    def royals(self, color):
        return [s for s in range(64) if self.sq[s] and self.sq[s].color == color and self.types[self.sq[s].kind].royal]

    def in_check(self, color=None):
        color = color or self.turn
        return any(self.is_attacked(s, other(color)) for s in self.royals(color))

    def pseudo_moves(self, color=None):
        color = color or self.turn
        return [m for s in range(64) if self.sq[s] and self.sq[s].color == color for m in self.piece_moves(s)]

    def legal_moves(self, color=None):
        color = color or self.turn
        out = []
        for m in self.pseudo_moves(color):
            self.push(m)
            if not self.in_check(color):
                out.append(m)
            self.pop()
        return out

    # -- 두기 / 무르기 --------------------------------------------------------------
    def push(self, m):
        p = self.sq[m.frm]
        captured = self.sq[m.to]
        self.history.append((m, captured, p))
        self.sq[m.to] = Piece(p.color, m.promo or p.kind, True)
        self.sq[m.frm] = None
        self.turn = other(self.turn)
        return captured

    def pop(self):
        m, captured, p = self.history.pop()
        self.sq[m.frm] = p
        self.sq[m.to] = captured
        self.turn = other(self.turn)
        return m

    # -- 결과 ---------------------------------------------------------------------
    def outcome(self):
        """None(진행 중) / ('checkmate', 이긴 색) / ('stalemate', None) / ('royal_lost', 이긴 색)"""
        for color in ('w', 'b'):
            if self.types and any(t.royal for t in self.types.values()) and not self.royals(color) \
                    and any(self.types[p.kind].royal for p in self.sq if p):
                return ('royal_lost', other(color))
        if self.legal_moves():
            return None
        return ('checkmate', other(self.turn)) if self.in_check() else ('stalemate', None)
