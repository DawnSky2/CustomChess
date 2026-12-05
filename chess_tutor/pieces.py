"""
pieces.py — 기물 정의(data/pieces.json)를 읽어서 움직임 패턴으로 바꾼다.

기물 하나의 움직임 = 패턴 여러 개
    leap  : 한 번에 그 칸으로 뛴다 (중간에 다른 기물이 있어도 됨)   예) 나이트 [1, 2]
    slide : 그 방향으로 막힐 때까지 미끄러진다 (range로 최대 칸 수) 예) 룩 [1, 0]
    sym   : 적은 방향을 대칭으로 늘린다
            all  = (±x, ±y)와 (±y, ±x) 8방향   예) [1, 2] → 나이트의 8칸
            lr   = 좌우만                        예) 폰의 잡기 [1, 1] → 왼쪽·오른쪽 대각선 앞
            none = 적은 그대로
    mode  : both(이동·잡기) / move(빈칸으로만) / capture(잡을 때만)
    first : 그 기물이 처음 움직일 때만 (폰의 두 칸 전진)
    세로(y) +는 '자기 쪽에서 앞'이라, 흑은 자동으로 뒤집힌다.

기물 옵션
    royal          : 이 기물이 잡히면(체크메이트) 진다 (킹)
    pawn           : 마지막 줄에 닿으면 promote_to 중 하나로 승진, 두 칸 전진 뒤 앙파상 대상, 50수 규칙의 '폰 이동'
    castle         : 캐슬링을 할 수 있는 왕 (royal과 함께)
    castle_partner : 캐슬링 상대가 될 수 있는 기물 (룩)
    name           : 강사 봇이 설명할 때 쓰는 이름

표준 기물은 data/pieces.json, 사용자가 만든 기물(C1, C2, ...)은 프로젝트 폴더의 custom_pieces.json (maker.py)
"""
import json
import os
from dataclasses import dataclass, field

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')
CUSTOM_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'custom_pieces.json')


@dataclass(frozen=True)
class Pattern:
    dx: int
    dy: int
    kind: str          # 'leap' 또는 'slide'
    range: int         # slide 최대 칸 수 (leap은 1)
    mode: str          # 'both' / 'move' / 'capture'
    first: bool


@dataclass
class PieceType:
    letter: str
    name: str
    patterns: list
    royal: bool = False
    pawn: bool = False
    castle: bool = False
    castle_partner: bool = False
    promote_to: list = field(default_factory=list)

    def describe(self):
        """사람이 읽는 움직임 설명 (강사 봇이 '이 기물은 어떻게 움직여?'에 답할 때)"""
        parts = []
        for p in self.patterns:
            how = '뛰기' if p.kind == 'leap' else ('미끄러지기' if p.range >= 8 else f'최대 {p.range}칸 미끄러지기')
            what = {'both': '', 'move': ' (이동만)', 'capture': ' (잡을 때만)'}[p.mode]
            when = ' (처음에만)' if p.first else ''
            parts.append(f'({p.dx},{p.dy}) {how}{what}{when}')
        return f'{self.name}: ' + ', '.join(dict.fromkeys(parts))


def expand(vectors, sym):
    """대칭으로 방향 늘리기"""
    out = []
    for x, y in vectors:
        if sym == 'all':
            cands = [(sx * a, sy * b) for a, b in ((x, y), (y, x)) for sx in (1, -1) for sy in (1, -1)]
        elif sym == 'lr':
            cands = [(x, y), (-x, y)]
        else:
            cands = [(x, y)]
        for c in cands:
            if c not in out and c != (0, 0):
                out.append(c)
    return out


def parse_piece(letter, spec):
    patterns = []
    for m in spec['moves']:
        kind = 'leap' if 'leap' in m else 'slide'
        rng = 1 if kind == 'leap' else int(m.get('range', 8))
        for dx, dy in expand(m[kind], m.get('sym', 'all')):
            patterns.append(Pattern(dx, dy, kind, rng, m.get('mode', 'both'), bool(m.get('first', False))))
    return PieceType(letter=letter, name=spec.get('name', letter), patterns=patterns,
                     royal=bool(spec.get('royal', False)), pawn=bool(spec.get('pawn', False)),
                     castle=bool(spec.get('castle', False)), castle_partner=bool(spec.get('castle_partner', False)),
                     promote_to=list(spec.get('promote_to', [])))


def load_pieces(path=None, custom=True):
    """{글자: PieceType}  표준 기물 + (custom이면) 사용자가 만든 기물"""
    with open(path or os.path.join(DATA, 'pieces.json'), 'r', encoding='utf-8') as f:
        raw = json.load(f)
    if custom and os.path.exists(CUSTOM_PATH):
        with open(CUSTOM_PATH, 'r', encoding='utf-8') as f:
            raw.update(json.load(f))
    return {k: parse_piece(k, v) for k, v in raw.items() if not k.startswith('_')}


def load_variant(name):
    with open(os.path.join(DATA, 'variants', f'{name}.json'), 'r', encoding='utf-8') as f:
        return json.load(f)
