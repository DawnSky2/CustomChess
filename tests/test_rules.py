"""
규칙 검사

1) perft: 국면에서 정해진 깊이까지 둘 수 있는 모든 수순의 개수.
   체스 프로그래밍에서 규칙 구현을 검증할 때 쓰는 알려진 값(chessprogramming.org의 Perft Results)과 비교한다.
   캐슬링·앙파상·승진·체크 회피가 섞인 국면들이라, 이 값이 하나라도 다르면 규칙 어딘가가 틀린 것이다.
2) 무승부 규칙과 특수 규칙의 작은 사례들

실행: python tests/test_rules.py          (빠른 검사, 수십 초)
      python tests/test_rules.py --full   (깊은 검사 포함, 수 분)
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from chess_tutor.board import Board, parse_sq  # noqa: E402
from chess_tutor.pieces import load_pieces, parse_piece  # noqa: E402

START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1'
PERFT = [
    # (이름, FEN, [깊이 1, 2, 3, ... 의 개수], 빠른 검사에서 쓸 최대 깊이)
    ('start', START, [20, 400, 8902, 197281, 4865609], 3),
    ('kiwipete', 'r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1', [48, 2039, 97862, 4085603], 2),
    ('position3', '8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1', [14, 191, 2812, 43238, 674624], 4),
    ('position4', 'r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1', [6, 264, 9467, 422333], 3),
    ('position5', 'rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8', [44, 1486, 62379, 2103487], 2),
    ('position6', 'r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10', [46, 2079, 89890], 2),
]


def custom_types():
    """검사용: 표준 기물 + 커스텀 기물 하나 (사용자의 custom_pieces.json과 무관)"""
    types = load_pieces(custom=False)
    types['A'] = parse_piece('A', {'name': 'C1', 'moves': [{'leap': [[0, 2]], 'sym': 'none'},
                                                          {'slide': [[1, 0]], 'sym': 'none'}]})
    return types


def perft(b, d):
    if d == 0:
        return 1
    moves = b.legal_moves()
    if d == 1:
        return len(moves)
    n = 0
    for m in moves:
        b.push(m)
        n += perft(b, d - 1)
        b.pop()
    return n


def play(b, moves):
    for a, c in moves:
        m = next((m for m in b.legal_moves() if m.frm == parse_sq(a) and m.to == parse_sq(c)), None)
        assert m is not None, f'{a}{c} not legal'
        b.push(m)


def check(name, cond):
    print(f'{"OK  " if cond else "FAIL"} {name}')
    assert cond, name


def special_rules():
    # 앙파상: 실제로 두어서 생긴 경우 (e4 a6 e5 d5 → exd6)
    b = Board('standard')
    play(b, [('e2', 'e4'), ('a7', 'a6'), ('e4', 'e5'), ('d7', 'd5')])
    ep = [m for m in b.legal_moves() if m.flag == 'ep']
    check('en passant available after d7-d5', len(ep) == 1 and ep[0].to == parse_sq('d6'))
    b.push(ep[0])
    check('en passant removes the d5 pawn', b.sq[parse_sq('d5')] is None and b.sq[parse_sq('d6')].kind == 'P')
    b.pop()
    check('undo en passant restores pawn', b.sq[parse_sq('d5')].kind == 'P' and b.sq[parse_sq('e5')].kind == 'P')
    play(b, [('g1', 'f3'), ('h7', 'h6')])
    check('en passant expires after one move', not any(m.flag == 'ep' for m in b.legal_moves()))

    # 캐슬링
    b = Board.from_fen('r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1')
    castles = sorted(m.to for m in b.legal_moves() if m.flag == 'castle')
    check('both castles available', castles == [parse_sq('c1'), parse_sq('g1')])
    m = next(m for m in b.legal_moves() if m.flag == 'castle' and m.to == parse_sq('g1'))
    b.push(m)
    check('king g1, rook f1 after O-O', b.sq[parse_sq('g1')].kind == 'K' and b.sq[parse_sq('f1')].kind == 'R'
          and b.sq[parse_sq('h1')] is None)
    b.pop()
    check('undo castling', b.sq[parse_sq('e1')].kind == 'K' and b.sq[parse_sq('h1')].kind == 'R'
          and not b.sq[parse_sq('h1')].moved)
    b = Board.from_fen('r3kr2/8/8/8/8/8/8/R3K2R w KQq - 0 1')      # 흑 룩 f8이 f1을 공격
    check('no castling through attacked square', parse_sq('g1') not in [m.to for m in b.legal_moves() if m.flag == 'castle'])
    b = Board.from_fen('r3k2r/8/8/8/8/8/8/R3K2R w - - 0 1')
    check('no castling without rights', not any(m.flag == 'castle' for m in b.legal_moves()))
    b = Board.from_fen('4k3/8/8/8/8/8/8/R3K2r w Q - 0 1')
    check('no castling out of check', not any(m.flag == 'castle' for m in b.legal_moves()))

    # 무승부: 50수 규칙
    b = Board.from_fen('4k3/8/8/8/8/8/8/R3K3 w - - 99 60')
    play(b, [('a1', 'a2')])
    check('fifty-move rule', b.outcome() == ('fifty_moves', None))
    # 같은 국면 3번
    b = Board('standard')
    loop = [('g1', 'f3'), ('g8', 'f6'), ('f3', 'g1'), ('f6', 'g8')]
    play(b, loop)
    check('twice is not a draw yet', b.outcome() is None)
    play(b, loop)
    check('threefold repetition', b.outcome() == ('repetition', None))
    # 기물 부족
    check('K vs K', Board.from_fen('8/8/8/4k3/8/8/8/4K3 w - - 0 1').outcome() == ('insufficient', None))
    check('K+N vs K', Board.from_fen('8/8/8/4k3/8/8/8/4K1N1 w - - 0 1').outcome() == ('insufficient', None))
    check('K+R vs K is not', Board.from_fen('8/8/8/4k3/8/8/8/4K1R1 w - - 0 1').outcome() is None)
    check('K+custom vs K is not', Board.from_fen('8/8/8/4k3/8/8/8/4K1A1 w - - 0 1', custom_types()).outcome() is None)
    # 체크메이트·스테일메이트
    b = Board('standard')
    play(b, [('f2', 'f3'), ('e7', 'e5'), ('g2', 'g4'), ('d8', 'h4')])
    check("fool's mate", b.outcome() == ('checkmate', 'b'))
    check('stalemate', Board.from_fen('7k/5Q2/6K1/8/8/8/8/8 b - - 0 1').outcome() == ('stalemate', None))
    # 커스텀 기물: 제작 화면에서 찍은 그대로 (앞으로 2칸 뛰기 + 오른쪽으로 미끄러지기), 흑은 위아래가 뒤집힘
    b = Board.from_fen('4k3/8/8/8/3A4/8/8/4K3 w - - 0 1', custom_types())
    got = sorted(m.to for m in b.legal_moves() if m.frm == parse_sq('d4'))
    want = sorted(parse_sq(x) for x in ['d6', 'e4', 'f4', 'g4', 'h4'])
    check('custom piece moves as drawn (white)', got == want)
    b = Board.from_fen('4k3/8/8/8/3a4/8/8/4K3 b - - 0 1', custom_types())
    got = sorted(m.to for m in b.legal_moves() if m.frm == parse_sq('d4'))
    want = sorted(parse_sq(x) for x in ['d2', 'e4', 'f4', 'g4', 'h4'])
    check('custom piece flipped for black', got == want)
    # 해시: 수를 두고 무르면 원래 값
    b = Board.from_fen(PERFT[1][1])
    k = b.key
    for m in b.legal_moves():
        b.push(m)
        b.pop()
    check('hash restored after push/pop', b.key == k and b.key == b.compute_key())


def main(full=False):
    for name, fen, counts, quick in PERFT:
        depth = len(counts) if full else quick
        for d in range(1, depth + 1):
            b = Board.from_fen(fen)
            t = time.time()
            got = perft(b, d)
            print(f'{"OK  " if got == counts[d - 1] else "FAIL"} perft {name} depth {d}: {got} '
                  f'(expected {counts[d - 1]})  {time.time() - t:.1f}s')
            assert got == counts[d - 1]
    special_rules()
    print('ok')


if __name__ == '__main__':
    main('--full' in sys.argv)
