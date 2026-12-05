"""
엔진 검사: 가지치기를 끈 탐색이 단순 알파베타(Reference)와 같은 점수를 내는지, 가지치기·시간 제한·전술·무승부

실행: python tests/test_engine.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from chess_tutor.board import Board, parse_sq  # noqa: E402
from chess_tutor.engine import Engine, MATE, mate_in  # noqa: E402
from chess_tutor.pieces import load_pieces, parse_piece  # noqa: E402

FENS = [
    'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1',
    'r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4',
    'r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1',
    'r2q1rk1/pp2bppp/2n1bn2/3p4/3P4/2NBBN2/PP3PPP/R2Q1RK1 w - - 0 10',
]


class Reference(Engine):
    """비교용 단순 알파베타 + 정지 탐색 (평가 함수는 같음)"""
    def ref_quiesce(self, b, alpha, beta, qd):
        stand = self.evaluate(b)
        if stand >= beta or qd == 0:
            return stand
        alpha = max(alpha, stand)
        mover = b.turn
        captures = [m for s in list(b.where[mover]) for m in b.piece_moves(s, captures_only=True)]
        for m in captures:
            b.push(m)
            if not b.in_check(mover):
                alpha = max(alpha, -self.ref_quiesce(b, -beta, -alpha, qd - 1))
            b.pop()
            if alpha >= beta:
                break
        return alpha

    def ref_search(self, b, depth, alpha, beta, ply=0):
        moves = b.legal_moves()
        if not moves:
            return -MATE + ply if b.in_check() else 0.0
        if depth == 0:
            return self.ref_quiesce(b, alpha, beta, self.q_depth)
        best = -2 * MATE
        for m in moves:
            b.push(m)
            best = max(best, -self.ref_search(b, depth - 1, -beta, -alpha, ply + 1))
            b.pop()
            alpha = max(alpha, best)
            if alpha >= beta:
                break
        return best


failures = []


def check(name, ok, detail=''):
    print(f'{"OK  " if ok else "FAIL"} {name} {detail}')
    if not ok:
        failures.append(name)


def same_scores():
    for i, fen in enumerate(FENS):
        b = Board.from_fen(fen)
        ref, new = Reference(b.types, prune=False), Engine(b.types, prune=False)
        for depth in (2, 3):
            want = ref.ref_search(b, depth, -2 * MATE, 2 * MATE)
            m, got, line = new.best_move(b, depth)
            check(f'best_move score position {i} depth {depth}', abs(want - got) < 1e-9, f'{got:+.3f} vs {want:+.3f}')
        bad = 0                                           # score_move: 수마다 점수가 같고 수순이 있음
        for m in b.legal_moves():
            new.best_move(b, 2)
            score, line = new.score_move(b, m)
            b.push(m)
            want = -ref.ref_search(b, 1, -2 * MATE, 2 * MATE, 1)
            b.pop()
            if abs(want - score) > 1e-9 or (abs(score) < MATE - 100 and len(line) < 1):
                bad += 1
        check(f'score_move position {i} depth 2', bad == 0)
        first = new.best_move(b, 3)
        check(f'best_move position {i} is repeatable', new.best_move(b, 3)[:2] == first[:2])


def pruned_search():
    """가지치기: 같은 깊이에서 점수 차이가 작고 노드 수는 줄어야 함"""
    worst, saved = 0.0, []
    for fen in FENS:
        b = Board.from_fen(fen)
        exact, pruned = Engine(b.types, prune=False), Engine(b.types)
        for d in (3, 4):
            _, s1, _ = exact.best_move(b, d)
            _, s2, _ = pruned.best_move(b, d)
            worst = max(worst, abs(s1 - s2))
            saved.append(pruned.nodes / max(1, exact.nodes))
    check('pruned score close to exact (depth 3-4)', worst <= 0.5, f'largest difference {worst:.2f}')
    check('pruning searches fewer nodes', sum(saved) / len(saved) < 1.0, f'{sum(saved) / len(saved):.0%} of nodes')


def time_limit():
    b = Board.from_fen(FENS[3])
    key = b.key
    e = Engine(b.types, depth=20, time_limit=1.0)
    t = time.perf_counter()
    m, s, line = e.best_move(b)
    dt = time.perf_counter() - t
    check('time limit respected', dt < 1.6 and m in b.legal_moves(), f'{dt:.2f}s, depth {e.reached}')
    check('board unchanged after timeout', b.key == key and not b.history)


def tactics():
    b = Board.from_fen('6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1')
    m, s, line = Engine(b.types, depth=3).best_move(b)
    check('finds back-rank mate in 1', m.frm == parse_sq('a1') and m.to == parse_sq('a8') and mate_in(s) == 1)
    b = Board.from_fen('r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4')
    m, s, line = Engine(b.types, depth=3).best_move(b)
    check("finds scholar's mate", m.to == parse_sq('f7') and mate_in(s) == 1)
    b = Board.from_fen('R5k1/5ppp/8/8/8/8/5PPP/6K1 b - - 0 1')
    check('no move when mated', Engine(b.types).best_move(b)[0] is None)


def draws_in_search():
    b = Board.from_fen('rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1')
    e = Engine(b.types)
    for f, t in [('g1', 'f3'), ('g8', 'f6'), ('f3', 'g1'), ('f6', 'g8')]:
        b.push(next(m for m in b.legal_moves() if m.frm == parse_sq(f) and m.to == parse_sq(t)))
    check('repeated position scores 0 inside search', e.negamax(b, 2, -2 * MATE, 2 * MATE, ply=1)[0] == 0.0)
    b = Board.from_fen('4k3/8/8/8/8/8/4P3/4K2R w - - 100 80')
    check('50-move position scores 0 inside search', e.negamax(b, 2, -2 * MATE, 2 * MATE, ply=1)[0] == 0.0)


def custom_variant():
    types = load_pieces(custom=False)                  # 비숍 + 나이트 기물
    knight = [[1, 2], [2, 1], [-1, 2], [-2, 1], [1, -2], [2, -1], [-1, -2], [-2, -1]]
    types['A'] = parse_piece('A', {'name': 'C1', 'moves': [{'leap': knight, 'sym': 'none'},
                                                          {'slide': [[1, 1], [-1, 1], [1, -1], [-1, -1]], 'sym': 'none'}]})
    b = Board({'rows': ['rnbqkbnr', 'pppppppp', '........', '........', '........', '........', 'PPPPPPPP', 'RNBQKANR']}, types)
    m, s, line = Engine(b.types, depth=3).best_move(b)
    check('custom variant search', m in b.legal_moves())


def main():
    same_scores()
    pruned_search()
    time_limit()
    tactics()
    draws_in_search()
    custom_variant()
    assert not failures, failures
    print('ok')


if __name__ == '__main__':
    main()
