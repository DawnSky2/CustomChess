"""규칙 검사: 표준 체스의 수 개수(perft)가 알려진 값과 같은지
(캐슬링·앙파상은 4수 안에는 나오지 않아서 이 값과 비교할 수 있음: 20, 400, 8902, 197281)"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from chess_tutor.board import Board, Move, parse_sq  # noqa: E402


def perft(b, d):
    if d == 0:
        return 1
    n = 0
    for m in b.legal_moves():
        b.push(m)
        n += perft(b, d - 1)
        b.pop()
    return n


def main(depth=3):
    b = Board('standard')
    for d, want in zip(range(1, depth + 1), [20, 400, 8902, 197281]):
        t = time.time()
        got = perft(b, d)
        print(f'perft({d}) = {got} (expected {want}) {"OK" if got == want else "FAIL"}  {time.time() - t:.1f}s')
        assert got == want

    # 체크메이트 (바보의 메이트): f3 e5 g4 Qh4#
    b = Board('standard')
    for a, c in [('f2', 'f3'), ('e7', 'e5'), ('g2', 'g4'), ('d8', 'h4')]:
        m = Move(parse_sq(a), parse_sq(c))
        assert m in b.legal_moves(), (a, c)
        b.push(m)
    print('fool\'s mate:', b.outcome())
    assert b.outcome() == ('checkmate', 'b')

    # 커스텀 기물: 데모 배치에서 첫 수 개수
    c = Board('custom_demo')
    print('custom_demo first moves:', len(c.legal_moves()))
    print('ok')


if __name__ == '__main__':
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 3)
