"""
coach.py — 강사 봇: 질문 종류를 구분하고 엔진/오프닝 데이터로 답한다.

질문 종류: why(방금 둔 수 평가), hint(추천 수), threat(상대의 노림수), opening(오프닝 설명),
          piece(기물 움직임과 가치), values(기물 가치 목록), help(질문 예시)
"""
from chess_tutor.engine import Engine
from chess_tutor.explain import Explainer, reason_text, template
from chess_tutor.opening import find_move, get_book, opening_text

HELP = ('이렇게 물어보세요: "왜?" (방금 둔 수 평가) · "힌트" (지금 좋은 수) · "위협?" (상대가 노리는 것) · '
        '"무슨 오프닝이야?" · "나이트는 어떻게 움직여?" · "기물 가치"')


class Coach:
    def __init__(self, types, settings):
        self.types = types
        self.bot = Engine(types, depth=settings['bot_depth'], time_limit=settings['bot_time'])
        self.engine = Engine(types, depth=settings['tutor_depth'], time_limit=settings['tutor_time'])
        self.explainer = Explainer(self.engine)
        self.book = get_book()
        self.last_facts = None

    # -- 질문 구분 ---------------------------------------------------------------
    def intent(self, q):
        q = q.replace(' ', '')
        if any(w in q for w in ('오프닝', '정석', '오프닝이름')):
            return 'opening'
        if any(w in q for w in ('힌트', '추천', '뭐둬', '뭘둬', '좋은수', '어디둬', '최선')):
            return 'hint'
        if any(w in q for w in ('위협', '노려', '노리', '위험')):
            return 'threat'
        if any(t.name in q for t in self.types.values()) and any(w in q for w in ('어떻게', '움직', '뭐야', '무엇', '설명')):
            return 'piece'
        if any(w in q for w in ('가치', '점수')):
            return 'values'
        if any(w in q for w in ('왜', '이유', '설명', '어때', '평가', '실수')):
            return 'why'
        return 'help'

    # -- 답하기 -----------------------------------------------------------------
    def explain_move(self, before, move):
        """방금 둔 수를 평가해 기본 문장을 만든다. 오프닝 데이터에 있는 수는 손해 2점 미만이면 'book'으로 평가."""
        f = self.last_facts = self.explainer.explain(before, move)
        after = before.copy()
        after.push(move)
        opening = self.book.reached(after)
        if opening:
            f['opening'] = opening
        book = self.book.book_moves(before)
        if book:                                          # 오프닝 데이터에 이어지는 수가 있는 국면
            texts = [(before.move_text(find_move(before, uci)), name) for uci, name in book]
            names = dict(texts)
            played = before.move_text(move)
            usual, usual_name = texts[0]
            if played in names:
                bk = {'in_book': True, 'name': names[played]}
                if played != usual:
                    bk.update(usual=usual, usual_name=usual_name)
                if f['loss'] < 2.0:
                    if f['loss'] >= 1.0:
                        bk['engine_loss'] = f['loss']
                    f['verdict'], f['verdict_text'] = 'book', '오프닝 데이터에 있는 수'
                    f['best_reasons'], f['best_line'] = [], []
                f['book'] = bk
            elif f['loss'] < 1.0:                         # 데이터에 없는 수: 대표 수를 함께 알려 줌
                f['book'] = {'in_book': False, 'usual': usual, 'usual_name': usual_name}
                if f['verdict'] in ('best', 'good'):
                    f['verdict_text'] = '엔진 계산으로는 큰 차이 없는 수'
        line = self.opening_line(after, before.turn)
        if line:                                          # 오프닝 단계: 엔진 예상 대신 데이터의 수순
            f['opening_line'] = line
            f['plan'] = [p for p in f['plan'] if p['type'] != 'next_move']
        card = self.book.idea_at(after)
        if card:
            f['opening_idea'] = {'name_ko': card['ko'], 'ideas': card['ideas'], 'sources': card['sources']}
        return template(f)

    def opening_line(self, after, color):
        """데이터의 다음 수마다 대표 수순을 따라간 뒤, 끝 국면의 엔진 평가가 color에게 가장 좋은 것
        → {'name': 오프닝 이름, 'moves': ['흑 Bc5', ...], 'score': 점수} 또는 None"""
        best = None
        for uci, _ in self.book.book_moves(after)[:5]:
            b = after.copy()
            m = find_move(b, uci)
            first = ('백 ' if b.turn == 'w' else '흑 ') + b.move_text(m)
            b.push(m)
            rest = self.book.main_line(b, plies=3)
            name = (rest or {}).get('name') or self.book.name_at(b)
            end = rest['board'] if rest else b
            if not name or not end.legal_moves():
                continue
            score = self.engine.best_move(end, depth=2)[1]
            score = score if end.turn == color else -score
            if best is None or score > best['score']:
                best = {'name': name, 'moves': [first] + (rest['moves'] if rest else []), 'score': round(score, 2)}
        return best

    def ask(self, question, board):
        """질문에 답한다 → 문장"""
        kind = self.intent(question)
        if kind == 'why':
            if not self.last_facts:
                return '아직 평가할 수가 없어요. 먼저 한 수 둬 보세요.'
            return template(self.last_facts)
        if kind == 'hint':
            m, best, line = self.engine.best_move(board)
            if m is None:
                return '둘 수 있는 수가 없어요.'
            line = line[1:]
            note = ''
            for uci, name in self.book.book_moves(board):  # 손해 1점 미만인 오프닝 데이터의 수를 우선
                bm = find_move(board, uci)
                score, bline = (best, line) if bm == m else self.engine.score_move(board, bm)
                if best - score < 1.0:
                    m, line = bm, bline
                    note = f'오프닝 데이터에서 이어지는 줄이 가장 많은 수예요{" (" + name + ")" if name else ""}.'
                    break
            reasons = self.explainer.line_reasons(board, m, line, board.turn)[0]
            if note:
                reasons = [{'type': 'book', 'text': note}] + reasons
            return f'추천 수: {board.move_text(m)}\n' + '\n'.join('· ' + reason_text(r) for r in reasons)
        if kind == 'opening':
            facts = self.book.identify(board)
            return opening_text(facts)
        if kind == 'threat':
            facts = self.explainer.threats(board)
            if not facts:
                return '상대는 지금 둘 수 있는 수가 없어요.'
            return (f'상대({facts["side"]})가 지금 둔다면 {facts["move"]}을(를) 노려요.\n'
                    + '\n'.join('· ' + reason_text(r) for r in facts['reasons']))
        if kind == 'piece':
            t = next(t for t in sorted(self.types.values(), key=lambda t: -len(t.name)) if t.name in question)
            v = self.engine.values[t.letter]
            value = '킹이라서 잡히면 져요' if t.royal else f'가치 약 {v:.1f}점 (기대 기동력 {self.engine.mobility[t.letter]:.1f}칸)'
            return f'{t.describe()} — {value}'
        if kind == 'values':
            vals = sorted(((t.name, self.engine.values[k]) for k, t in self.types.items() if not t.royal), key=lambda x: -x[1])
            a, b, p = self.engine.line
            return ('기물 가치 (판이 붐빈 정도 p={:.2f}에서의 기대 기동력 × {:.2f} {:+.2f}):\n'.format(p, a, b)
                    + ', '.join(f'{n} {v:.1f}' for n, v in vals))
        return HELP

    def bot_move(self, board):
        return self.bot.best_move(board)[0]
