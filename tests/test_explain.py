"""강사 설명 검사: 알려진 상황에서 올바른 이유가 나오는지"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from chess_tutor.board import Board, Move, parse_sq  # noqa: E402
from chess_tutor.engine import Engine  # noqa: E402
from chess_tutor.explain import Explainer, template  # noqa: E402


def play(b, moves):
    for a, c in moves:
        m = Move(parse_sq(a), parse_sq(c))
        assert m in b.legal_moves(), (a, c)
        b.push(m)


def check(title, b, a, c, expect_types):
    e = Engine(b.types, depth=2)
    t = time.time()
    f = Explainer(e).explain(b, Move(parse_sq(a), parse_sq(c)))
    types = {r['type'] for r in f['reasons']} | {'best:' + r['type'] for r in f['best_reasons']}
    ok = all(x in types for x in expect_types)
    print(f'--- {title} ({time.time() - t:.1f}s) {"OK" if ok else "FAIL"}  {sorted(types)}')
    print(template(f))
    assert ok, expect_types
    return f


def main():
    # 1) 체크메이트를 놓침: 1.e4 e5 2.Qh5 Nc6 3.Bc4 Nf6 → 4.d3 (Qxf7# 가능)
    b = Board('standard')
    play(b, [('e2', 'e4'), ('e7', 'e5'), ('d1', 'h5'), ('b8', 'c6'), ('f1', 'c4'), ('g8', 'f6')])
    check('missed mate', b, 'd2', 'd3', ['best:checkmate'])

    # 2) 체크메이트를 둠
    check('mate', b, 'h5', 'f7', ['checkmate'])

    # 3) 퀸을 피하다 폰을 줌: 1.e4 e5 2.Qh5 Nf6 → 3.Qh3 (Nxe4로 폰 손해, Qxe5+가 더 좋음)
    b = Board('standard')
    play(b, [('e2', 'e4'), ('e7', 'e5'), ('d1', 'h5'), ('g8', 'f6')])
    check('drops a pawn', b, 'h5', 'h3', ['loses_material', 'best:check'])

    # 3b) 퀸을 폰이 잡을 수 있는 칸으로: 백 퀸 d1→d4, 흑 폰 e5가 잡음
    rows = ['....k...', '........', '........', '....p...', '........', '........', '........', '...QK...']
    b = Board({'rows': rows})
    check('queen into pawn', b, 'd1', 'd4', ['loses_material'])

    # 3c) 상대 폰 승진을 막지 않음: 흑 폰 c2가 c1으로 승진
    rows = ['....k...', '........', '........', '........', '........', '........', '..p.....', '...QK...']
    b = Board({'rows': rows})
    check('allows promotion', b, 'd1', 'g4', ['promotion'])

    # 4) 나이트 포크: 백 나이트가 c7로 가서 킹(e8)과 룩(a8)을 동시에 공격
    rows = ['r...k...', '........', '........', '.N......', '........', '........', '........', '....K...']
    b = Board({'rows': rows})
    check('fork', b, 'b5', 'c7', ['fork', 'check'])

    # 5) 커스텀 기물: 대주교(비숍+나이트)로 공짜 퀸 잡기
    rows = ['....k...', '........', '...q....', '........', '..A.....', '........', '........', '....K...']
    b = Board({'rows': rows})
    check('custom piece capture', b, 'c4', 'd6', ['captures'])
    print('ok')


if __name__ == '__main__':
    main()
