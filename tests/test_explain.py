"""강사 설명 검사: 알려진 상황에서 올바른 이유가 나오는지"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from chess_tutor.board import Board, Move, parse_sq  # noqa: E402
from chess_tutor.engine import Engine  # noqa: E402
from chess_tutor.explain import Explainer, sequence, template  # noqa: E402
from chess_tutor.pieces import load_pieces, parse_piece  # noqa: E402


def play(b, moves):
    for a, c in moves:
        m = Move(parse_sq(a), parse_sq(c))
        assert m in b.legal_moves(), (a, c)
        b.push(m)


def check(title, b, a, c, expect_types):
    e = Engine(b.types, depth=2)
    t = time.time()
    m = next(x for x in b.legal_moves() if x.frm == parse_sq(a) and x.to == parse_sq(c))  # 캐슬링·앙파상 표시가 붙은 수
    f = Explainer(e).explain(b, m)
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
    f = check('missed mate', b, 'd2', 'd3', ['best:checkmate', 'defends', 'opens_line'])
    plans = {p['type'] for p in f['plan']}
    assert plans >= {'undeveloped', 'plan_castle'}, plans

    # 2) 체크메이트를 둠
    f = check('mate', b, 'h5', 'f7', ['checkmate'])
    assert '· (체크메이트): 백 Qxf7#' in template(f)
    assert sequence('예상 수순', ['백 Rb8+', '흑 Rxb8 (룩 잡음)', '백 Rxb8#']) == '· (체크메이트): 백 Rb8+ → 흑 Rxb8 (룩 잡음) → 백 Rxb8#'
    assert sequence('더 좋은 수', ['백 Nf3', '흑 Nc6']) == '· 더 좋은 수: 백 Nf3 → 흑 Nc6'

    # 3) 퀸을 피하다 폰을 줌: 1.e4 e5 2.Qh5 Nf6 → 3.Qh3 (Nxe4로 폰 손해, Qxe5+가 더 좋음)
    b = Board('standard')
    play(b, [('e2', 'e4'), ('e7', 'e5'), ('d1', 'h5'), ('g8', 'f6')])
    check('drops a pawn', b, 'h5', 'h3', ['loses_material', 'best:check'])

    # 3b) 퀸을 폰이 잡을 수 있는 칸으로: 백 퀸 d1→d4, 흑 폰 e5가 잡음
    rows = ['....k...', '........', '........', '....p...', '........', '........', '........', '...QK...']
    b = Board({'rows': rows})
    check('queen into pawn', b, 'd1', 'd4', ['loses_material', 'threatens'])

    # 3c) 상대 폰 승진을 막지 않음: 흑 폰 c2가 c1으로 승진
    rows = ['....k...', '........', '........', '........', '........', '........', '..p.....', '...QK...']
    b = Board({'rows': rows})
    check('allows promotion', b, 'd1', 'g4', ['promotion', 'defends'])

    # 4) 나이트 포크: 백 나이트가 c7로 가서 킹(e8)과 룩(a8)을 동시에 공격
    rows = ['r...k...', '........', '........', '.N......', '........', '........', '........', '....K...']
    b = Board({'rows': rows})
    check('fork', b, 'b5', 'c7', ['fork', 'check'])

    # 4a) 핀: 비숍이 b5로 가서 d7의 나이트를 e8의 킹에 묶음
    rows = ['....k...', '...n....', 'B.......', '........', '........', '........', '........', '....K...']
    f = check('pin', Board({'rows': rows}), 'a6', 'b5', ['pin'])
    pin = next(r for r in f['reasons'] if r['type'] == 'pin')
    assert pin['square'] == 'd7' and pin['royal'], pin
    assert f['before_after']['from'] == 'a6' and 'd7의 나이트' in f['before_after']['targets'], f['before_after']

    # 4b) 캐슬링, 앙파상
    b = Board.from_fen('r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 6 5')
    f = check('castling', b, 'e1', 'g1', [])
    assert any(r['type'] == 'castles' and r['partner_to'] == 'f1' for r in f['reasons'] + f['best_reasons']) \
        or 'castles' in str(f)
    b = Board.from_fen('4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 2')
    f = check('en passant', b, 'e5', 'd6', ['captures'])
    cap = next(r for r in f['reasons'] if r['type'] == 'captures')
    assert cap['square'] == 'd5' and cap.get('en_passant'), cap

    # 4c) '위협?': 차례만 넘긴 가상의 국면도 해시가 정확해야 함 (같은 국면 판정이 틀리지 않게)
    b = Board.from_fen('4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 2')
    e = Engine(b.types, depth=2)
    seen = []
    real = e.best_move
    e.best_move = lambda nb, depth=None: (seen.append(nb.key == nb.compute_key()), real(nb, depth))[1]
    Explainer(e).threats(b)
    assert seen == [True], seen
    print('--- threat position hash OK')

    # 5) 커스텀 기물 C1(나이트처럼 뛰기)로 공짜 퀸 잡기
    types = load_pieces(custom=False)
    types['A'] = parse_piece('A', {'name': 'C1', 'moves': [{'leap': [[1, 2], [-1, 2]], 'sym': 'none'}]})
    rows = ['....k...', '........', '...q....', '........', '..A.....', '........', '........', '....K...']
    b = Board({'rows': rows}, types)
    check('custom piece capture', b, 'c4', 'd6', ['captures'])
    print('ok')


if __name__ == '__main__':
    main()
