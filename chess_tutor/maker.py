"""
maker.py — 커스텀 기물 제작 (화면과 분리된 부분: 클릭 규칙, 저장/불러오기)

판 가운데(d4)에 새 기물을 두고, 갈 수 있는 칸을 클릭으로 정한다.
    1번 클릭 : 그 칸으로 뛰기 (leap, 가로막혀도 됨)
    2번 클릭 : 그 방향으로 막힐 때까지 미끄러지기 (slide)
    3번 클릭 : 취소
찍은 그대로가 규칙이다 (대칭 자동 없음). '위'는 자기 쪽에서 앞이라, 흑 기물은 위아래가 뒤집혀 적용된다.
만든 기물은 C1, C2, ... 이라는 이름으로 custom_pieces.json(프로젝트 폴더)에 저장한다.

다음 단계는 배치: 공식 체스 배치에서 시작해서, 백은 1~2줄, 흑은 7~8줄의 칸을 골라 기물을 바꾼다.
"""
import json
import os
from math import gcd

from chess_tutor.board import Board
from chess_tutor.pieces import CUSTOM_PATH as PATH, load_variant
ORIGIN = (3, 3)                                   # d4: 기물 제작 판에서 새 기물이 놓이는 칸
LETTERS = 'ACDEFGHIJLMOSTUVWXYZ'                 # 판 배치에 쓰는 내부 글자 (표준 KQRBNP 제외)


def direction(v):
    """(2, 4) → (1, 2): 미끄러질 때 한 걸음"""
    g = gcd(abs(v[0]), abs(v[1]))
    return (v[0] // g, v[1] // g)


class Draft:
    """만들고 있는 기물 하나"""

    def __init__(self, leaps=(), slides=()):
        self.leaps = [tuple(v) for v in leaps]
        self.slides = [tuple(v) for v in slides]

    def click(self, v):
        """제작 판에서 (기물 기준) v 칸을 클릭: 없음 → 뛰기 → 미끄러지기 → 없음"""
        if v == (0, 0):
            return
        d = direction(v)
        if d in self.slides:
            self.slides.remove(d)
        elif v in self.leaps:
            self.leaps.remove(v)
            self.slides.append(d)
            self.leaps = [x for x in self.leaps if direction(x) != d]    # 같은 방향 뛰기는 제거
        else:
            self.leaps.append(v)

    def state(self, v):
        """그림용: 'slide' / 'leap' / None"""
        if v != (0, 0) and direction(v) in self.slides:
            return 'slide'
        return 'leap' if v in self.leaps else None

    def empty(self):
        return not self.leaps and not self.slides

    def spec(self, name):
        moves = []
        if self.leaps:
            moves.append({'leap': [list(v) for v in self.leaps], 'sym': 'none'})
        if self.slides:
            moves.append({'slide': [list(v) for v in self.slides], 'sym': 'none'})
        return {'name': name, 'moves': moves}

    @classmethod
    def from_spec(cls, spec):
        leaps, slides = [], []
        for m in spec['moves']:
            (leaps if 'leap' in m else slides).extend(m.get('leap') or m.get('slide'))
        return cls(leaps, slides)


def load_custom(path=None):
    """{글자: {'name': 'C1', 'moves': [...]}} (파일이 없으면 빈 dict)"""
    path = path or PATH
    if not os.path.exists(path):
        return {}
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def save_custom(specs, path=None):
    with open(path or PATH, 'w', encoding='utf-8') as f:
        json.dump(specs, f, ensure_ascii=False, indent=1)


def next_slot(specs):
    """새 기물의 (글자, 이름): 비어 있는 가장 작은 번호. 꽉 차면 None"""
    used = {s['name'] for s in specs.values()}
    letter = next((c for c in LETTERS if c not in specs), None)
    if letter is None:
        return None
    n = next(i for i in range(1, len(LETTERS) + 2) if f'C{i}' not in used)
    return letter, f'C{n}'


# -- 배치 ------------------------------------------------------------------------
def standard_rows():
    return list(load_variant('standard')['rows'])


def set_square(rows, x, y, kind, color):
    """rows(위 = 8번째 줄)의 (x, y) 칸에 color('w'/'b') 쪽 kind(대문자 글자, None이면 빈칸)를 놓은 새 rows"""
    ch = '.' if kind is None else (kind if color == 'w' else kind.lower())
    rows = list(rows)
    r = 7 - y
    rows[r] = rows[r][:x] + ch + rows[r][x + 1:]
    return rows


def clean_rows(rows, types):
    """지워진 커스텀 기물은 빈칸으로"""
    return [''.join(c if c == '.' or c.upper() in types else '.' for c in row) for row in rows]


def layout_problem(rows, types):
    """게임을 시작할 수 없는 이유 (없으면 None)"""
    for color, side in (('w', '백'), ('b', '흑')):
        kings = sum(1 for row in rows for c in row
                    if c != '.' and (c.isupper() == (color == 'w')) and types[c.upper()].royal)
        if kings != 1:
            return f'{side} 킹이 정확히 하나 있어야 해요 (지금 {kings}개).'
    for r, side, rank in ((0, '백', 8), (7, '흑', 1)):          # 승진 줄의 폰은 움직일 수 없음
        if any(c != '.' and (c.isupper() == (side == '백')) and types[c.upper()].pawn for c in rows[r]):
            return f'{side} 폰은 {rank}번째 줄(승진 줄)에 놓을 수 없어요.'
    b = Board({'name': '내 배치', 'rows': rows}, types)
    for color, side in (('w', '백'), ('b', '흑')):
        if b.in_check(color):
            return f'시작하자마자 {side} 킹이 공격받고 있어요. 배치를 바꿔 주세요.'
    return None
