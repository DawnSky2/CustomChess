"""
오프닝 검사

1. 데이터: Lichess 오프닝 3,865줄이 모두 이 프로그램의 규칙으로 둘 수 있는 수인지 (표를 만들며 확인)
2. 아이디어 카드: 카드마다 데이터에 그 오프닝이 있는지, 카드 속 '<칸>의 <기물>' 표현이
   그 오프닝의 대표 수순이 끝난 판과 맞는지 (예: 'c4의 비숍' → 정말 c4에 비숍이 있는지)
3. 알아보기: 이름, 다른 순서로 같은 국면(전치), 데이터에서 벗어남, 커스텀 배치
4. 강사 연결: '무슨 오프닝이야?' 질문, 수 설명에 오프닝 한 줄, AI가 사실에 없는 오프닝 이름을 말하면 막기

실행: python tests/test_opening.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from chess_tutor.board import Board, parse_sq  # noqa: E402
from chess_tutor.coach import Coach  # noqa: E402
from chess_tutor.explain import template  # noqa: E402
from chess_tutor.opening import find_move, get_book, opening_text  # noqa: E402
from chess_tutor.pieces import load_pieces  # noqa: E402
from chess_tutor.settings import DEFAULTS  # noqa: E402
from chess_tutor.tutor_ai import verify  # noqa: E402

CLAIM = re.compile(r'([a-h][1-8])의 (폰|나이트|비숍|룩|퀸|킹)')
failures = []


def check(name, ok, detail=''):
    print(f'{"OK  " if ok else "FAIL"} {name} {detail}')
    if not ok:
        failures.append(name)


def play(moves, layout=None):
    b = Board(layout or 'standard', load_pieces(custom=False))
    for u in moves.split():
        b.push(find_move(b, u))
    return b


def data_and_cards(book):
    book.build()                                          # 둘 수 없는 수가 있으면 여기서 오류
    check('all lines replayed', len(book.rows) == 3865 and len(book.named) > 3000, f'{len(book.named)} named positions')
    names = {t.name: k for k, t in load_pieces(custom=False).items()}
    for family, card in book.ideas.items():
        bad = []
        for line in card['moves']:
            b = play(line)                                # 카드의 기준 국면
            if book.card(b)[0] != family:
                bad.append(f'{line}: 다른 카드')
            for idea in card['ideas']:
                for sq, piece in CLAIM.findall(idea):
                    p = b.sq[parse_sq(sq)]
                    if p is None or p.kind != names[piece]:
                        bad.append(f'{line}: {sq}의 {piece}')
        named = any(k in book.named for line in card['moves'] for k in play(line).keys[1:])
        check(f'card {family}', not bad and named and card['sources'], ', '.join(bad))


def identify(book):
    f = book.identify(play('e2e4 e7e5 g1f3 b8c6 f1c4'))
    check('Italian Game', f.get('name') == 'Italian Game' and f['name_ko'] == '이탈리안 게임' and f['status'] == 'in_book')
    check('next moves from data', any('f8→c5' in n['move'] for n in f['next']), str(f['next'][:2]))
    a = book.identify(play('g1f3 d7d5 d2d4'))
    b = book.identify(play('d2d4 d7d5 g1f3'))
    check('transposition gives same name', a['name'] == b['name'], a['name'])
    f = book.identify(play('d2d4 d7d5 g1f3 g8f6 c1f4'))
    check('London card (1.d4 d5 2.Nf3 Nf6 3.Bf4)', f.get('family') == 'London System', f.get('name', ''))
    f = book.identify(play('d2d4 d7d5 c2c4 c7c5'))
    check('2...c5 is not given the QGD card (no 2...e6)', f.get('family') == "Queen's Gambit", f['name'])
    f = book.identify(play('d2d4 g8f6 c2c4 g7g6 b1c3 d7d5'))
    check('Grünfeld is not given the King\'s Indian card', f.get('family') != "King's Indian Defense", f['name'])
    f = book.identify(play('e2e4 e7e5 f2f4 g8f6'))
    check('King\'s Gambit line is not given the Petrov card', f.get('family') == "King's Gambit", f['name'])
    f = book.identify(play('d2d4 d7d5 g1f3 g8f6 c1f4 a7a6 h2h4 h7h5 a2a3'))
    check('out of book keeps last opening', f['status'] == 'out_of_book' and f['family'] == 'London System'
          and '벗어났어요' in opening_text(f))
    f = book.identify(Board('standard'))
    check('start position: no name yet', f['status'] == 'none' and '아직' in opening_text(f))
    rows = ['rnbqkbnr', 'pppppppp', '........', '........', '........', '........', 'PPPPPPPP', 'RNBQKBNR']
    f = book.identify(Board({'name': '내 배치', 'rows': rows}, load_pieces(custom=False)))
    check('custom layout has no opening', f['status'] == 'custom' and '커스텀' in opening_text(f))


def coach_and_ai(book):
    settings = dict(DEFAULTS, use_ai=False)
    coach = Coach(load_pieces(custom=False), settings)
    b = play('e2e4 e7e5 g1f3 b8c6')
    check('intent', coach.intent('지금 무슨 오프닝이야?') == 'opening' and coach.intent('이 오프닝 왜 좋아?') == 'opening')
    text, source = coach.ask('무슨 오프닝이야?', b)
    check('opening answer', 'Bc4' not in text and source == 'basic', text.split('\n')[0])
    m = find_move(b, 'f1c4')
    coach.explain_move(b, m)
    check('move explanation names the opening', '오프닝: 이탈리안 게임 (Italian Game, C50)' in template(coach.last_facts))
    # 오프닝 단계에서는 오프닝 데이터의 수를 추천
    b = play('e2e4 e7e5')
    check('hint after 1.e4 e5 is a book move (Nf3)', '나이트 g1→f3' in coach.ask('힌트', b)[0])
    text = coach.explain_move(b, find_move(b, 'g1f3'))
    check('2.Nf3 is a known opening move, no "better move"', '오프닝 데이터에 있는 수' in text and '더 좋은 수' not in text)
    text = coach.explain_move(b, find_move(b, 'a2a4'))
    check('2.a4 is not in the data and the usual move is named', '데이터에 있는 수는 아니에요' in text and 'g1→f3' in text)
    text = coach.explain_move(b, find_move(b, 'f2f4'))
    check("King's Gambit: known, with the engine's pawn loss stated", '킹스 갬빗' in text and '얕은 계산' in text)
    b = play('e2e4 e7e5 g1f3 b8c6 f1c4 f8c5')
    text = coach.explain_move(b, find_move(b, 'c4f7'))
    check('Jerome Gambit (gives a bishop): engine verdict kept', text.split(':')[1].strip().startswith('실수'))
    facts = book.identify(play('e2e4 e7e5 g1f3 b8c6 f1c4'))
    names = coach.tutor.names
    good = '지금은 이탈리안 게임이에요. 백 비숍이 f7의 폰을 노려요.'
    bad = '지금은 시실리안 디펜스예요. 백 비숍이 f7의 폰을 노려요.'
    check('AI text with facts passes', verify(good, facts, names) == [], str(verify(good, facts, names)))
    check('AI text with a made-up opening is rejected', any('시실리안' in p for p in verify(bad, facts, names)),
          str(verify(bad, facts, names)))


def main():
    book = get_book()
    data_and_cards(book)
    identify(book)
    coach_and_ai(book)
    assert not failures, failures
    print('ok')


if __name__ == '__main__':
    main()
