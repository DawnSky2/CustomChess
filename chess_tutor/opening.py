"""
opening.py — 오프닝 이름·다음 수·아이디어 조회 (표준 체스 배치에서만)

data/openings.tsv       : Lichess 오프닝 데이터 (CC0), tools/build_openings.py로 변환
data/opening_ideas.json : 주요 오프닝 16개의 아이디어 카드 (출처 포함)
오프닝 이름은 국면 해시로 찾는다 (수순 순서가 달라도 같은 국면이면 같은 오프닝).
"""
import json
import os

from chess_tutor.board import Board, parse_sq
from chess_tutor.pieces import DATA, load_pieces

STANDARD = '표준 체스'


def find_move(b, uci):
    """uci 문자열('e2e4') → 이 판의 Move"""
    frm, to = parse_sq(uci[:2]), parse_sq(uci[2:4])
    promo = uci[4:].upper() or None
    for m in b.piece_moves(frm) + b.castling_moves(b.turn):
        if m.frm == frm and m.to == to and m.promo == promo:
            return m
    raise ValueError(uci)


_BOOK = None


def get_book():
    """OpeningBook 싱글턴"""
    global _BOOK
    if _BOOK is None:
        _BOOK = OpeningBook()
    return _BOOK


class OpeningBook:
    def __init__(self):
        self.rows = []                                   # (eco, name, pgn, [uci, ...])
        with open(os.path.join(DATA, 'openings.tsv'), encoding='utf-8') as f:
            for line in f:
                if line.startswith('#') or line.startswith('eco\t'):
                    continue
                eco, name, pgn, moves = line.rstrip('\n').split('\t')
                self.rows.append((eco, name, pgn, moves.split()))
        with open(os.path.join(DATA, 'opening_ideas.json'), encoding='utf-8') as f:
            self.ideas = {k: v for k, v in json.load(f).items() if not k.startswith('_')}
        self.named = None                                # 국면 해시 → (eco, name, pgn)
        self.nexts = None                                # 국면 해시 → {수(uci): 다음 국면 해시}
        self.count = None                                # 국면 해시 → 그 국면을 지나는 데이터 줄 수
        self.card_at = None                              # 국면 해시 → 아이디어 카드 이름 (카드의 기준 국면)

    def build(self):
        """모든 수순을 두어 보며 국면 해시 → 이름/다음 수/카드 표를 만든다 (다 만든 뒤 한 번에 공개: named를 마지막에)"""
        named, nexts, count, card_at = {}, {}, {}, {}
        b = Board('standard', load_pieces(custom=False))
        path = []                                        # 지금 판에 둔 수들
        for eco, name, pgn, moves in sorted(self.rows, key=lambda r: r[3]):
            common = 0
            while common < min(len(path), len(moves)) and path[common] == moves[common]:
                common += 1
            while len(path) > common:                    # 앞 수순과 다른 부분은 무르고
                b.pop()
                path.pop()
            for uci in moves[common:]:                   # 나머지를 두어 본다
                before = b.key
                b.push(find_move(b, uci))
                path.append(uci)
                nexts.setdefault(before, {})[uci] = b.key
            keys = b.keys
            for k in keys[1:]:
                count[k] = count.get(k, 0) + 1
            named.setdefault(b.key, (eco, name, pgn))
        while path:
            b.pop()
            path.pop()
        for family, card in self.ideas.items():
            for line in card['moves']:
                for uci in line.split():
                    b.push(find_move(b, uci))
                card_at[b.key] = family
                while b.history:
                    b.pop()
        self.nexts, self.count, self.card_at = nexts, count, card_at
        self.named = named

    def card(self, board):
        """지나온 국면 중 가장 최근 카드 → (계열 이름, 카드) 또는 (None, None)"""
        for k in reversed(board.keys):
            if k in self.card_at:
                family = self.card_at[k]
                return family, self.ideas[family]
        return None, None

    def identify(self, board):
        """지금 오프닝의 사실(dict): 이름, 데이터 안인지, 다음 수, 아이디어"""
        if board.variant_name != STANDARD:
            return {'type': 'opening', 'status': 'custom'}
        if self.named is None:
            self.build()
        found = None
        for k in reversed(board.keys):                   # 이름이 붙은 가장 마지막 국면
            if k in self.named:
                found = self.named[k]
                break
        nexts = self.nexts.get(board.key, {})
        facts = {'type': 'opening', 'status': 'in_book' if nexts or board.key in self.named else 'out_of_book'}
        if found is None:
            facts['status'] = 'none' if not board.history else facts['status']
            facts['next'] = self.next_moves(board, nexts)
            return facts
        eco, name, pgn = found
        key, card = self.card(board)
        facts.update({'eco': eco, 'name': name, 'moves': pgn, 'next': self.next_moves(board, nexts)})
        if card:
            facts.update({'family': key, 'name_ko': card['ko'], 'ideas': card['ideas'], 'sources': card['sources']})
        facts['title'] = title(facts)
        return facts

    def reached(self, board):
        """방금 수로 이름 있는 국면에 들어왔으면 짧은 오프닝 사실, 아니면 None"""
        if board.variant_name != STANDARD:
            return None
        if self.named is None:
            self.build()
        found = self.named.get(board.key)
        if not found:
            return None
        eco, name, pgn = found
        key, card = self.card(board)
        out = {'name': name, 'eco': eco}
        if card:
            out.update({'family': key, 'name_ko': card['ko']})
        out['title'] = title(out)
        return out

    def name_at(self, board):
        """이 국면에 붙은 오프닝 이름, 없으면 None"""
        found = self.named.get(board.key) if self.named else None
        return found[1] if found else None

    def book_moves(self, board):
        """데이터에 있는 다음 수 → [(uci, 이름 또는 None)], 이어지는 줄이 많은 순"""
        if board.variant_name != STANDARD:
            return []
        if self.named is None:
            self.build()
        nexts = self.nexts.get(board.key, {})
        out = sorted(nexts.items(), key=lambda kv: -self.count.get(kv[1], 0))
        return [(uci, self.named[child][1] if child in self.named else None) for uci, child in out]

    def main_line(self, board, plies=4):
        """이어지는 줄이 가장 많은 수를 따라간 수순 → {'moves': ['흑 Nc6', ...], 'name': 마지막 이름, 'board': 끝 국면} 또는 None"""
        if board.variant_name != STANDARD:
            return None
        if self.named is None:
            self.build()
        b = board.copy()
        moves, name = [], None
        for _ in range(plies):
            nexts = self.nexts.get(b.key)
            if not nexts:
                break
            uci, child = max(nexts.items(), key=lambda kv: self.count.get(kv[1], 0))
            m = find_move(b, uci)
            moves.append(('백 ' if b.turn == 'w' else '흑 ') + b.move_text(m))
            b.push(m)
            if child in self.named:
                name = self.named[child][1]
        return {'moves': moves, 'name': name, 'board': b} if moves else None

    def idea_at(self, board):
        """지금 국면이 아이디어 카드의 기준 국면이면 그 카드 (방금 그 오프닝에 들어온 경우), 아니면 None"""
        if board.variant_name != STANDARD:
            return None
        if self.named is None:
            self.build()
        family = self.card_at.get(board.key)
        return self.ideas[family] if family else None

    def next_moves(self, board, nexts, limit=4):
        """다음 수 목록 (이어지는 줄이 많은 순)"""
        out = []
        for uci, child in sorted(nexts.items(), key=lambda kv: -self.count.get(kv[1], 0))[:limit]:
            m = find_move(board, uci)
            named = self.named.get(child)
            out.append({'move': board.move_text(m), 'name': named[1] if named else None})
        return out


def title(f):
    """'이탈리안 게임 (Italian Game, C50)' 또는 'Italian Game: Giuoco Piano (C53) · 이탈리안 게임 계열'"""
    if 'name_ko' not in f:
        return f'{f["name"]} ({f["eco"]})'
    if f['name'] == f['family']:
        return f'{f["name_ko"]} ({f["name"]}, {f["eco"]})'
    return f'{f["name"]} ({f["eco"]}) · {f["name_ko"]} 계열'


def opening_text(f):
    """사실 → 기본 문장"""
    if f['status'] == 'custom':
        return '커스텀 배치라서 알려진 오프닝이 없어요. 오프닝 설명은 공식 체스 배치에서만 할 수 있어요.'
    if 'name' not in f:
        lines = ['아직 이름이 붙은 오프닝 수순이 아니에요.']
    else:
        if f['status'] == 'out_of_book':
            lines = [f'마지막으로 맞았던 오프닝: {f["title"]}. 지금은 데이터에 있는 수순에서 벗어났어요.']
        else:
            lines = [f'지금 오프닝: {f["title"]}']
        lines.append(f'대표 수순: {f["moves"]}')
        for idea in f.get('ideas', []):
            lines.append('· ' + idea)
    if f.get('next'):
        lines.append('데이터에서 이어지는 수: ' + ', '.join(
            n['move'] + (f' ({n["name"]})' if n['name'] else '') for n in f['next']))
    if f.get('sources'):
        lines.append('출처: ' + ' · '.join(f['sources']))
    return '\n'.join(lines)
