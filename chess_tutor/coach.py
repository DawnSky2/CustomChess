"""
coach.py — 강사 봇: 질문을 알아듣고, 엔진으로 사실을 계산하고, 문장으로 답한다. (화면과 분리)

질문 종류 (키워드로 구분)
    why    : "왜?", "이유", "설명"           → 방금 내가 둔 수의 평가와 이유
    hint   : "힌트", "추천", "뭐 둬", "좋은 수" → 지금 최선의 수와 그 이유
    threat : "위협", "노려", "노리는"          → 상대가 지금 노리는 것
    piece  : 기물 이름 + "어떻게/움직/뭐야"     → 그 기물의 움직임과 자동 계산된 가치
    values : "가치", "점수"                  → 모든 기물의 가치 (기대 기동력으로 계산)
    help   : 그 외 → 질문 예시 (AI가 켜져 있으면 방금 수의 facts로 자유 질문에 답해 봄)
"""
from chess_tutor.engine import Engine
from chess_tutor.explain import Explainer, reason_text, template
from chess_tutor.tutor_ai import Tutor

HELP = ('이렇게 물어보세요: "왜?" (방금 둔 수 평가) · "힌트" (지금 좋은 수) · "위협?" (상대가 노리는 것) · '
        '"대주교는 어떻게 움직여?" · "기물 가치"')


class Coach:
    def __init__(self, types, settings):
        self.types = types
        self.bot = Engine(types, depth=settings['bot_depth'])
        self.engine = Engine(types, depth=settings['tutor_depth'])
        self.explainer = Explainer(self.engine)
        self.tutor = Tutor([t.name for t in types.values()], settings['ai_model'], settings['use_ai'])
        self.last_facts = None

    # -- 질문 구분 ---------------------------------------------------------------
    def intent(self, q):
        q = q.replace(' ', '')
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
    def on_player_move(self, before, move):
        """내가 수를 둔 직후 자동 평가 → (문장, 출처)"""
        self.last_facts = self.explainer.explain(before, move)
        return self.tutor.answer(self.last_facts, '방금 내가 둔 수가 어땠는지 설명해 줘.', template(self.last_facts))

    def ask(self, question, board):
        kind = self.intent(question)
        if kind == 'why':
            if not self.last_facts:
                return '아직 평가할 수가 없어요. 먼저 한 수 둬 보세요.', 'basic'
            return self.tutor.answer(self.last_facts, question, template(self.last_facts))
        if kind == 'hint':
            analysis = self.engine.analyze(board)
            if not analysis:
                return '둘 수 있는 수가 없어요.', 'basic'
            m, _, line = analysis[0]
            reasons, text = self.explainer.line_reasons(board, m, line, board.turn)
            facts = {'side': '백' if board.turn == 'w' else '흑', 'best': board.move_text(m),
                     'reasons': reasons, 'line': text}
            basic = f'추천 수: {facts["best"]}\n' + '\n'.join('· ' + reason_text(r) for r in reasons)
            return self.tutor.answer(facts, question + ' (추천 수와 그 이유를 설명해 줘)', basic)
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
            return self.tutor.answer(self.last_facts, question, HELP)
        return HELP, 'basic'

    def bot_move(self, board):
        m, score, line = self.bot.best_move(board)
        return m
