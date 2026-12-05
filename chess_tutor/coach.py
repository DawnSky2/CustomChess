"""
coach.py — 강사 봇: 질문 종류를 구분하고 엔진/오프닝 데이터로 답한다.

질문 종류: why(방금 둔 수 평가), hint(추천 수), threat(상대의 노림수), opening(오프닝 설명),
          piece(기물 움직임과 가치), values(기물 가치 목록), help(질문 예시)
"""
from chess_tutor.engine import Engine
from chess_tutor.explain import Explainer, reason_text, template
from chess_tutor.opening import find_move, get_book, opening_text
from chess_tutor.tutor_ai import Tutor

HELP = ('이렇게 물어보세요: "왜?" (방금 둔 수 평가) · "힌트" (지금 좋은 수) · "위협?" (상대가 노리는 것) · '
        '"무슨 오프닝이야?" · "나이트는 어떻게 움직여?" · "기물 가치"')


class Coach:
    def __init__(self, types, settings):
        self.types = types
        self.bot = Engine(types, depth=settings['bot_depth'], time_limit=settings['bot_time'])
        self.engine = Engine(types, depth=settings['tutor_depth'], time_limit=settings['tutor_time'])
        self.explainer = Explainer(self.engine)
        self.book = get_book()
        names = [t.name for t in types.values()] + self.book.names()
        self.tutor = Tutor(names, settings['ai_model'], settings['use_ai'])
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
    MOVE_QUESTION = '방금 내가 둔 수가 어땠는지 설명해 줘.'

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
        return template(f)

    def polish(self, facts, basic):
        """기본 문장을 AI 문장으로 다듬는다 → (문장, 출처)"""
        return self.tutor.answer(facts, self.MOVE_QUESTION, basic)

    def ask(self, question, board):
        """질문에 답한다 → (문장, 출처)"""
        kind = self.intent(question)
        if kind == 'why':
            if not self.last_facts:
                return '아직 평가할 수가 없어요. 먼저 한 수 둬 보세요.', 'basic'
            return self.tutor.answer(self.last_facts, question, template(self.last_facts), fallback=HELP)
        if kind == 'hint':
            m, best, line = self.engine.best_move(board)
            if m is None:
                return '둘 수 있는 수가 없어요.', 'basic'
            line = line[1:]
            note = ''
            for uci, name in self.book.book_moves(board):  # 손해 1점 미만인 오프닝 데이터의 수를 우선
                bm = find_move(board, uci)
                score, bline = (best, line) if bm == m else self.engine.score_move(board, bm)
                if best - score < 1.0:
                    m, line = bm, bline
                    note = f'오프닝 데이터에서 이어지는 줄이 가장 많은 수예요{" (" + name + ")" if name else ""}.'
                    break
            reasons, text = self.explainer.line_reasons(board, m, line, board.turn)
            if note:
                reasons = [{'type': 'book', 'text': note}] + reasons
            facts = {'side': '백' if board.turn == 'w' else '흑', 'best': board.move_text(m),
                     'reasons': reasons, 'line': text}
            basic = f'추천 수: {facts["best"]}\n' + '\n'.join('· ' + reason_text(r) for r in reasons)
            return self.tutor.answer(facts, question + ' (추천 수와 그 이유를 설명해 줘)', basic)
        if kind == 'opening':
            facts = self.book.identify(board)
            return self.tutor.answer(facts, question + ' (지금 오프닝을 설명해 줘)', opening_text(facts))
        if kind == 'threat':
            facts = self.explainer.threats(board)
            if not facts:
                return '상대는 지금 둘 수 있는 수가 없어요.', 'basic'
            basic = (f'상대({facts["side"]})가 지금 둔다면 {facts["move"]}을(를) 노려요.\n'
                     + '\n'.join('· ' + reason_text(r) for r in facts['reasons']))
            return self.tutor.answer(facts, question + ' (상대가 노리는 수를 설명해 줘)', basic)
        if kind == 'piece':
            t = next(t for t in sorted(self.types.values(), key=lambda t: -len(t.name)) if t.name in question)
            v = self.engine.values[t.letter]
            value = '킹이라서 잡히면 져요' if t.royal else f'가치 약 {v:.1f}점 (기대 기동력 {self.engine.mobility[t.letter]:.1f}칸)'
            return f'{t.describe()} — {value}', 'basic'
        if kind == 'values':
            vals = sorted(((t.name, self.engine.values[k]) for k, t in self.types.items() if not t.royal), key=lambda x: -x[1])
            a, b, p = self.engine.line
            return ('기물 가치 (판이 붐빈 정도 p={:.2f}에서의 기대 기동력 × {:.2f} {:+.2f}):\n'.format(p, a, b)
                    + ', '.join(f'{n} {v:.1f}' for n, v in vals)), 'basic'
        if self.last_facts and self.tutor.status.startswith('AI:'):
            return self.tutor.answer(self.last_facts, question, template(self.last_facts), fallback=HELP)
        return HELP, 'basic'

    def bot_move(self, board):
        return self.bot.best_move(board)[0]
