"""
gui.py — pygame 화면: 기물 제작 → 배치 → 게임(나 = 백, 봇 = 흑) + 강사 채팅

조작: 기물 클릭 → 칸 클릭으로 두기, 채팅 입력 후 Enter
      F1 힌트 · F2 위협 · F3 오프닝 · Ctrl+Z 무르기 · F5 새 게임 · ESC 끝내기
강사 평가·봇 계산은 작업 스레드, AI 문장은 별도 스레드에서 처리한다 (화면 멈춤 방지).
"""
import queue
import threading

import pygame

from chess_tutor.board import Board, Piece
from chess_tutor.coach import Coach, HELP
from chess_tutor.engine import piece_values
from chess_tutor.maker import (ORIGIN, Draft, can_place, clean_rows, layout_problem, load_custom, next_slot,
                               save_custom, set_square, standard_rows)
from chess_tutor.pieces import load_pieces, parse_piece
from chess_tutor.settings import load_settings

W, H = 1200, 760
SQ = 84
BX, BY = 32, 44
PANEL_X = BX + SQ * 8 + 28
LIGHT, DARK = (238, 222, 190), (181, 136, 99)
BG, TEXT, SUB = (24, 26, 34), (235, 235, 240), (150, 155, 170)
HIL, MOVE_DOT, LAST = (246, 214, 92), (40, 40, 40), (205, 210, 120)
GLYPH = {'K': '♚', 'Q': '♛', 'R': '♜', 'B': '♝', 'N': '♞', 'P': '♟'}
SOURCE_COLOR = {'ai': (120, 200, 255), 'basic': (190, 190, 200)}
PENDING = 'AI 문장 만드는 중...'                        # AI 문장 대기 중 표시
LEAP_COLOR, SLIDE_COLOR = (70, 170, 90), (70, 120, 220)
BUTTON, BUTTON_TEXT = (60, 66, 86), (235, 235, 240)


def square_rect(x, y):
    """판의 (열 x, 줄 y) 칸이 화면에서 차지하는 사각형 (y=0이 아래쪽 1번째 줄)"""
    return pygame.Rect(BX + x * SQ, BY + (7 - y) * SQ, SQ, SQ)


def square_at(pos):
    """화면 좌표 → (x, y), 판 밖이면 None"""
    x, y = (pos[0] - BX) // SQ, 7 - (pos[1] - BY) // SQ
    return (x, y) if 0 <= x < 8 and 0 <= y < 8 else None


def font(size, names='malgungothic,applesdgothicneo,nanumgothic,notosanscjkkr,notosanssc,notosanscjksc'):
    return pygame.font.SysFont(names, size)


def wrap(text, f, width):
    """한글도 글자 단위로 줄바꿈"""
    out = []
    for para in text.split('\n'):
        line = ''
        for ch in para:
            if f.size(line + ch)[0] > width and line:
                out.append(line)
                line = ch.lstrip() if ch == ' ' else ch
            else:
                line += ch
        out.append(line)
    return out


class App:
    def __init__(self, screen):
        self.screen = screen
        self.settings = load_settings()
        self.f = font(18)
        self.f_small = font(14)
        self.f_title = font(22)
        self.f_piece = font(22)
        self.f_glyph = pygame.font.SysFont('segoeuisymbol,dejavusans,notosanssymbols2', 62)
        self.has_glyphs = self.f_glyph.size(GLYPH['K'])[0] > 10      # 체스 기호 글꼴 지원 여부
        self.types = load_pieces()
        self.jobs = queue.Queue()
        self.results = queue.Queue()
        self.ai_jobs = queue.Queue()                     # AI 문장 작업 큐
        self.game_no = 0                                 # 이전 게임의 AI 결과 무시용 번호
        threading.Thread(target=self.worker, daemon=True).start()
        threading.Thread(target=self.ai_worker, daemon=True).start()
        self.mode = 'play'                 # 'play' 게임 / 'make' 기물 제작 / 'place' 배치
        self.layout = None                 # 내 배치 (None이면 공식 체스)
        self.buttons = []                  # (영역, 할 일), 매 프레임 새로 만듦
        self.text_cache = {}               # (글꼴, 글자, 색) → 그림
        self.wrap_cache = {}               # (글자, 폭) → 줄바꿈한 줄들
        self.state_cache = (None, None)    # (판 상태, (체크인지, 결과))
        pygame.key.set_text_input_rect(pygame.Rect(PANEL_X, H - 96, W - PANEL_X - 20, 40))   # IME 후보 창 위치
        self.started = False               # 첫 게임 시작 여부
        self.new_game()
        self.open_maker()
        self.maker_msg = ('먼저 커스텀 기물을 만들어 보세요. 만들지 않고 [다음: 배치하기]로 넘어가면 '
                          '공식 체스 기물로 배치할 수 있어요.')

    # -- 게임 -------------------------------------------------------------------
    def new_game(self):
        if self.layout:
            self.board = Board({'name': '내 배치', 'rows': self.layout}, self.types)
        else:
            self.board = Board('standard', self.types)
        self.coach = Coach(self.types, self.settings)
        self.game_no += 1
        self.selected = None
        self.targets = []
        self.busy = False
        self.chat = []
        self.wrap_cache.clear()
        self.input = ''
        self.composing = ''
        self.scroll = 0
        self.say(f'새 게임: {self.board.variant_name}. 당신은 백이에요. 강사 상태: {self.coach.tutor.status}', 'basic')
        self.say(HELP, 'basic')

    def text(self, f, s, color):
        """글자 그림 (같은 글자는 다시 그리지 않음)"""
        key = (id(f), s, color)
        surf = self.text_cache.get(key)
        if surf is None:
            if len(self.text_cache) > 3000:            # 캐시 크기 제한
                self.text_cache.clear()
            surf = self.text_cache[key] = f.render(s, True, color)
        return surf

    def wrapped(self, s, width):
        key = (s, width)
        if key not in self.wrap_cache:
            self.wrap_cache[key] = wrap(s, self.f, width)
        return self.wrap_cache[key]

    def game_state(self):
        """(체크 여부, outcome), 판이 바뀔 때만 다시 계산"""
        b = self.board
        key = (id(b), tuple(b.keys), b.halfmove, b.turn)
        if self.state_cache[0] != key:
            self.state_cache = (key, (b.in_check(), b.outcome()))
        return self.state_cache[1]

    def say(self, text, source, who='강사'):
        self.chat.append((who, text, source))
        self.scroll = 0

    def worker(self):
        """뒤에서 무거운 계산"""
        while True:
            kind, args = self.jobs.get()
            try:
                if kind == 'move':
                    before, move = args
                    if self.settings['auto_explain']:
                        basic = self.coach.explain_move(before, move)
                        if self.coach.tutor.status.startswith('AI:'):     # AI 문장은 나중에 교체
                            self.results.put(('say_pending', (basic, self.game_no)))
                            self.ai_jobs.put((self.game_no, self.coach, self.coach.last_facts, basic))
                        else:
                            self.results.put(('say', (basic, 'basic')))
                    after = before.copy()
                    after.push(move)
                    if after.outcome() is None:
                        self.results.put(('bot', self.coach.bot_move(after)))
                elif kind == 'ask':
                    self.results.put(('say', self.coach.ask(*args)))
            except Exception as e:                       # 계산 오류 시 메시지로 표시
                self.results.put(('say', (f'계산 중 오류: {e.__class__.__name__}: {e}', 'basic')))
            self.results.put(('done', None))

    def ai_worker(self):
        """AI 문장 만들기 → 결과는 ('polished', (게임 번호, 기본 문장, 문장, 출처))"""
        while True:
            game_no, coach, facts, basic = self.ai_jobs.get()
            try:
                text, source = coach.polish(facts, basic)
            except Exception as e:
                text, source = basic, f'basic (AI 오류: {e.__class__.__name__})'
            self.results.put(('polished', (game_no, basic, text, source)))

    def submit(self, kind, args):
        self.busy = True
        self.jobs.put((kind, args))

    def poll(self):
        while not self.results.empty():
            kind, val = self.results.get()
            if kind == 'say':
                text, source = val
                self.say(text, source)
            elif kind == 'say_pending':
                text, game_no = val
                if game_no == self.game_no:
                    self.say(text, PENDING)
            elif kind == 'polished':
                game_no, basic, text, source = val
                for i in range(len(self.chat) - 1, -1, -1):       # 기본 문장을 AI 문장으로 교체
                    who, old, src = self.chat[i]
                    if game_no == self.game_no and src == PENDING and old == basic:
                        self.chat[i] = (who, text, source)
                        break
            elif kind == 'bot' and val is not None:
                text = self.board.move_text(val)
                self.board.push(val)
                self.say(text, 'basic', who='봇')
                self.announce_outcome()
            elif kind == 'done':
                self.busy = self.jobs.qsize() > 0

    def announce_outcome(self):
        res = self.game_state()[1]
        if res:
            kind, winner = res
            text = {'checkmate': '체크메이트', 'stalemate': '스테일메이트 (무승부)',
                    'fifty_moves': '50수 동안 잡거나 폰을 움직이지 않음 (무승부)',
                    'repetition': '같은 국면이 세 번 나옴 (무승부)',
                    'insufficient': '양쪽 다 체크메이트할 기물이 부족함 (무승부)'}[kind]
            who = '' if winner is None else (' — 당신의 승리!' if winner == 'w' else ' — 봇의 승리')
            self.say(f'게임 끝: {text}{who}  (F5: 새 게임)', 'basic')

    def click(self, pos):
        for rect, action in self.buttons:
            if rect.collidepoint(pos):
                action()
                return
        if self.mode == 'make':
            self.maker_click(pos)
            return
        if self.mode == 'place':
            self.place_click(pos)
            return
        if self.busy or self.board.turn != 'w' or self.game_state()[1]:
            return
        at = square_at(pos)
        if at is None:
            return
        s = at[1] * 8 + at[0]
        p = self.board.sq[s]
        if self.selected is not None and s in [m.to for m in self.targets]:
            move = next(m for m in self.targets if m.to == s)
            before = self.board.copy()
            self.say(self.board.move_text(move), 'basic', who='나')
            self.board.push(move)
            self.selected, self.targets = None, []
            self.announce_outcome()
            self.submit('move', (before, move))
        elif p is not None and p.color == 'w':
            self.selected = s
            self.targets = [m for m in self.board.legal_moves() if m.frm == s]
        else:
            self.selected, self.targets = None, []

    def undo(self):
        if self.busy or not self.board.history:
            return
        n = 1 if self.board.turn == 'b' else 2           # 봇이 안 뒀으면 한 수만 무르기
        if len(self.board.history) < n:
            return
        for _ in range(n):
            self.board.pop()
        self.coach.last_facts = None
        self.selected, self.targets = None, []
        self.say('두 수를 물렀어요 (내 수 + 봇 수).' if n == 2 else '내 수를 물렀어요.', 'basic')

    def send(self):
        q = self.input.strip()
        self.input = ''
        if not q or self.busy:
            return
        self.say(q, 'basic', who='나')
        self.submit('ask', (q, self.board.copy()))

    # -- 그리기 -----------------------------------------------------------------
    def draw_grid(self, square_color, inside):
        """체스판 공통: 칸 색 square_color(x, y, 기본색), 칸 안 그리기 inside(x, y, 사각형), 좌표 글자"""
        s = self.screen
        for y in range(8):
            for x in range(8):
                r = square_rect(x, y)
                pygame.draw.rect(s, square_color(x, y, LIGHT if (x + y) % 2 else DARK), r)
                inside(x, y, r)
            s.blit(self.text(self.f_small, str(y + 1), SUB), (BX - 18, BY + (7 - y) * SQ + 4))
            s.blit(self.text(self.f_small, 'abcdefgh'[y], SUB), (BX + y * SQ + SQ // 2 - 4, BY + 8 * SQ + 4))

    def draw_board(self):
        s = self.screen
        last = self.board.history[-1][0] if self.board.history else None

        def color(x, y, c):
            sqi = y * 8 + x
            if sqi == self.selected:
                return HIL
            if last and sqi in (last.frm, last.to):
                return tuple((a + b) // 2 for a, b in zip(c, LAST))
            return c

        def inside(x, y, r):
            p = self.board.sq[y * 8 + x]
            if p:
                self.draw_piece(p, r)

        self.draw_grid(color, inside)
        for m in self.targets:
            r = square_rect(m.to % 8, m.to // 8)
            if self.board.sq[m.to]:
                pygame.draw.rect(s, (200, 60, 60), r, 4)
            else:
                pygame.draw.circle(s, MOVE_DOT, r.center, 10)

    def draw_piece(self, p, r, types=None):
        s = self.screen
        white = p.color == 'w'
        fill, edge = ((250, 250, 250), (30, 30, 30)) if white else ((30, 30, 30), (240, 240, 240))
        if p.kind in GLYPH and self.has_glyphs:
            g = self.text(self.f_glyph, GLYPH[p.kind], fill)
            o = self.text(self.f_glyph, GLYPH[p.kind], edge)
            for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
                s.blit(o, o.get_rect(center=(r.centerx + dx, r.centery + dy)))
            s.blit(g, g.get_rect(center=r.center))
        else:                                             # 커스텀 기물: 동그라미 + 이름 (C1, C2, ...)
            self.draw_circle_piece(r, (types or self.types)[p.kind].name, white)

    def draw_circle_piece(self, r, name, white=True):
        s = self.screen
        fill, edge = ((250, 250, 250), (30, 30, 30)) if white else ((30, 30, 30), (240, 240, 240))
        radius = min(r.w, r.h) // 2 - 7
        pygame.draw.circle(s, fill, r.center, radius)
        pygame.draw.circle(s, edge, r.center, radius, 3)
        t = self.text(self.f_piece, name, edge)
        s.blit(t, t.get_rect(center=r.center))

    def button(self, x, y, label, action, w=None):
        """버튼을 그리고 클릭 영역을 등록, 오른쪽 끝 x를 돌려줌"""
        t = self.text(self.f, label, BUTTON_TEXT)
        r = pygame.Rect(x, y, w or t.get_width() + 24, 36)
        pygame.draw.rect(self.screen, BUTTON, r, border_radius=6)
        self.screen.blit(t, t.get_rect(center=r.center))
        self.buttons.append((r, action))
        return r.right

    def draw_panel(self):
        s = self.screen
        x0, w = PANEL_X, W - PANEL_X - 20
        s.blit(self.text(self.f_title, f'강사 · {self.board.variant_name}', TEXT), (x0, 12))
        if not self.busy:
            self.button(W - 130, 10, '커스텀', self.open_maker, w=110)
        st = self.coach.tutor.status
        s.blit(self.text(self.f_small, st, SOURCE_COLOR['ai'] if st.startswith('AI:') else SUB), (x0, 42))
        # 채팅 (아래에서 위로)
        top, bottom = 70, H - 110
        y = bottom
        need = (bottom - top) // 24 + 1 + self.scroll     # 보이는 만큼만 (최근부터)
        lines = []
        for who, text, source in reversed(self.chat):
            color = TEXT if who == '나' else (SOURCE_COLOR['ai'] if source == 'ai' else (230, 230, 210) if who == '봇' else SOURCE_COLOR['basic'])
            block = [(f'[{who}]', SUB)] + [(ln, color) for ln in self.wrapped(text, w)]
            if who == '강사' and source != 'basic':
                block.append((('AI 문장' if source == 'ai' else source), SUB))
            lines = block + [('', TEXT)] + lines
            if len(lines) >= need:
                break
        lines = lines[:len(lines) - self.scroll] if self.scroll else lines
        for text, color in reversed(lines):
            y -= 24
            if y < top:
                break
            s.blit(self.text(self.f, text, color), (x0, y))
        # 입력칸
        box = pygame.Rect(x0, H - 96, w, 40)
        pygame.draw.rect(s, (40, 44, 58), box, border_radius=6)
        shown = self.input + self.composing
        t = self.text(self.f, shown or '질문을 입력하고 Enter (예: 왜?  힌트  위협?)', TEXT if shown else SUB)
        s.blit(t, (box.x + 10, box.y + 9))
        state = '계산 중...' if self.busy else ('당신 차례 (백)' if self.board.turn == 'w' else '봇 차례')
        check, result = self.game_state()
        if check and not result:
            state += ' · 체크!'
        s.blit(self.text(self.f_small, state + '   F1 힌트 · F2 위협 · F3 오프닝 · Ctrl+Z 무르기 · F5 새 게임', SUB),
               (x0, H - 44))

    def draw(self):
        self.screen.fill(BG)
        self.buttons = []
        if self.mode == 'make':
            self.draw_maker_board()
            self.draw_maker_panel()
        elif self.mode == 'place':
            self.draw_place_board()
            self.draw_place_panel()
        else:
            self.draw_board()
            self.draw_panel()
        pygame.display.flip()

    # -- 기물 제작 ----------------------------------------------------------------
    def open_maker(self):
        self.mode = 'make'
        self.specs = load_custom()             # {글자: {'name': 'C1', 'moves': [...]}}
        self.changed = False                   # 저장/삭제 여부
        self.editing = None
        self.new_draft()

    def unsaved(self):
        if self.editing is None:
            return False
        letter, name = self.editing
        if letter not in self.specs:
            return not self.draft.empty()
        return self.draft.spec(name) != self.specs[letter]

    def new_draft(self):
        dropped = self.unsaved()
        slot = next_slot(self.specs)
        self.editing = slot                    # (글자, 이름), 꽉 찼으면 None
        self.draft = Draft()
        self.value = None
        self.maker_msg = '저장하지 않은 변경은 버렸어요.' if dropped else ''
        if slot is None:
            self.maker_msg = '기물은 최대 20개까지 만들 수 있어요. 목록에서 골라 수정하거나 삭제하세요.'

    def edit(self, letter):
        dropped = self.unsaved()
        self.editing = (letter, self.specs[letter]['name'])
        self.draft = Draft.from_spec(self.specs[letter])
        self.maker_msg = '저장하지 않은 변경은 버렸어요.' if dropped else ''
        self.update_value()

    def update_value(self):
        """만드는 기물의 자동 계산 가치"""
        if self.draft.empty() or self.editing is None:
            self.value = None
            return
        types = load_pieces(custom=False)
        types['?'] = parse_piece('?', self.draft.spec(self.editing[1]))
        self.value = piece_values(types)[0]['?']

    def maker_click(self, pos):
        at = square_at(pos)
        if self.editing is None or at is None:
            return
        self.draft.click((at[0] - ORIGIN[0], at[1] - ORIGIN[1]))
        self.maker_msg = ''
        self.update_value()

    def save_piece(self):
        if self.editing is None:
            return
        if self.draft.empty():
            self.maker_msg = '갈 수 있는 칸을 하나 이상 정해 주세요.'
            return
        letter, name = self.editing
        self.specs[letter] = self.draft.spec(name)
        save_custom(self.specs)
        self.changed = True
        self.maker_msg = f'{name} 저장했어요.'

    def delete_piece(self):
        if self.editing is None or self.editing[0] not in self.specs:
            return
        letter, name = self.editing
        del self.specs[letter]
        save_custom(self.specs)
        self.changed = True
        self.new_draft()
        self.maker_msg = f'{name} 삭제했어요.'

    def leave_maker_ok(self):
        """저장 안 한 변경이 있으면 한 번은 경고 (두 번째 누르면 버림)"""
        if self.unsaved() and not self.maker_msg.startswith('저장하지 않은 변경이 있어요'):
            self.maker_msg = '저장하지 않은 변경이 있어요. 한 번 더 누르면 버리고 넘어가요.'
            return False
        return True

    def close_maker(self):
        if not self.started or not self.leave_maker_ok():
            return
        self.mode = 'play'
        if self.changed:                       # 기물이 바뀌면 강사·엔진 재생성
            self.types = load_pieces()
            self.new_game()
            self.say('기물이 바뀌어서 새 게임을 시작했어요.', 'basic')

    def draw_maker_board(self):
        s = self.screen

        def inside(x, y, r):
            state = self.draft.state((x - ORIGIN[0], y - ORIGIN[1]))
            if state == 'slide':
                pygame.draw.rect(s, SLIDE_COLOR, r.inflate(-6, -6), 5)
                pygame.draw.circle(s, SLIDE_COLOR, r.center, 10)
            elif state == 'leap':
                pygame.draw.circle(s, LEAP_COLOR, r.center, 16)

        self.draw_grid(lambda x, y, c: c, inside)
        self.draw_circle_piece(square_rect(*ORIGIN), self.editing[1] if self.editing else '')

    def draw_maker_panel(self):
        s = self.screen
        x0, w = PANEL_X, W - PANEL_X - 20
        s.blit(self.text(self.f_title, '커스텀 기물 만들기', TEXT), (x0, 12))
        if self.started:
            self.button(W - 190, 10, '게임으로 돌아가기', self.close_maker, w=170)
        self.button(W - 200, H - 56, '다음: 배치하기 →', self.open_place, w=180)
        y = 60
        for line, color in [('판의 칸을 클릭해서 이 기물이 갈 수 있는 곳을 정하세요.', TEXT),
                            ('1번: 그 칸으로 뛰기 (초록, 가로막혀도 됨)', LEAP_COLOR),
                            ('2번: 그 방향으로 막힐 때까지 (파랑)', SLIDE_COLOR),
                            ('3번: 취소   ·   위쪽이 앞 (흑은 위아래가 뒤집혀요)', SUB)]:
            s.blit(self.text(self.f, line, color), (x0, y))
            y += 26
        y += 10
        if self.editing:
            letter, name = self.editing
            what = '수정 중' if letter in self.specs else '새 기물'
            s.blit(self.text(self.f_title, f'{name} ({what})', TEXT), (x0, y))
            y += 32
            if self.value is not None:
                s.blit(self.text(self.f, f'자동 계산 가치: 약 {self.value:.1f}점  (나이트 2.9 · 룩 4.9 · 퀸 9.0)', SUB), (x0, y))
            y += 30
            right = self.button(x0, y, '저장', self.save_piece)
            right = self.button(right + 10, y, '새 기물', self.new_draft)
            if letter in self.specs:
                self.button(right + 10, y, '삭제', self.delete_piece)
            y += 46
        if self.maker_msg:
            for ln in self.wrapped(self.maker_msg, w):
                s.blit(self.text(self.f, ln, HIL), (x0, y))
                y += 24
        y += 10
        box = pygame.Rect(x0, y, w, H - y - 76)
        pygame.draw.rect(s, (34, 37, 48), box, border_radius=8)
        s.blit(self.text(self.f, '지금까지 만든 기물 (클릭해서 수정)', SUB), (x0 + 12, y + 10))
        y += 44
        if not self.specs:
            s.blit(self.text(self.f, '아직 없어요.', SUB), (x0 + 12, y))
        for letter, spec in sorted(self.specs.items(), key=lambda kv: int(kv[1]['name'][1:])):
            if y > box.bottom - 40:
                break
            d = Draft.from_spec(spec)
            label = f'{spec["name"]}   뛰기 {len(d.leaps)}칸 · 미끄러지기 {len(d.slides)}방향'
            if self.editing and self.editing[0] == letter:
                pygame.draw.rect(s, BUTTON, pygame.Rect(x0 + 6, y - 4, w - 12, 34), border_radius=6)
            s.blit(self.text(self.f, label, TEXT), (x0 + 16, y + 2))
            self.buttons.append((pygame.Rect(x0 + 6, y - 4, w - 12, 34), lambda k=letter: self.edit(k)))
            y += 40

    # -- 배치 -------------------------------------------------------------------
    def open_place(self):
        if not self.leave_maker_ok():
            return
        self.place_types = load_pieces()       # 만든 기물 포함
        self.place_rows = clean_rows(self.layout or standard_rows(), self.place_types)
        self.place_sel = None                  # 고른 칸 (x, y)
        self.place_msg = ''
        self.mode = 'place'

    def back_to_maker(self):
        self.mode = 'make'

    def place_click(self, pos):
        at = square_at(pos)
        if at is None:
            return
        if can_place(at[1]) is None:
            self.place_sel = None
            self.place_msg = '백은 1~2줄, 흑은 7~8줄에만 놓을 수 있어요.'
        else:
            self.place_sel = at
            self.place_msg = ''

    def put(self, kind):
        """고른 칸에 kind 기물 놓기 (None이면 비우기)"""
        if self.place_sel is None:
            self.place_msg = '먼저 판에서 칸을 고르세요.'
            return
        self.place_rows = set_square(self.place_rows, *self.place_sel, kind)
        self.place_msg = ''

    def reset_layout(self):
        self.place_rows = standard_rows()
        self.place_sel = None
        self.place_msg = '공식 체스 배치로 되돌렸어요.'

    def start_custom_game(self):
        problem = layout_problem(self.place_rows, self.place_types)
        if problem:
            self.place_msg = problem
            return
        self.types = self.place_types
        self.layout = None if self.place_rows == standard_rows() else self.place_rows
        self.mode = 'play'
        self.started = True
        self.new_game()

    def place_kinds(self):
        """팔레트 순서: 표준 기물, 그다음 C1, C2, ..."""
        std = [k for k in 'KQRBNP' if k in self.place_types]
        custom = sorted((k for k in self.place_types if k not in std),
                        key=lambda k: int(self.place_types[k].name[1:]))
        return std + custom

    def draw_place_board(self):
        def color(x, y, c):
            if self.place_sel == (x, y):
                return HIL
            return tuple(v * 2 // 3 for v in c) if can_place(y) is None else c    # 놓을 수 없는 줄은 어둡게

        def inside(x, y, r):
            ch = self.place_rows[7 - y][x]
            if ch != '.':
                self.draw_piece(Piece('w' if ch.isupper() else 'b', ch.upper(), False), r, self.place_types)

        self.draw_grid(color, inside)

    def draw_place_panel(self):
        s = self.screen
        x0, w = PANEL_X, W - PANEL_X - 20
        s.blit(self.text(self.f_title, '기물 배치', TEXT), (x0, 12))
        self.button(W - 190, 10, '← 기물 만들기', self.back_to_maker, w=170)
        y = 60
        for line in ['판에서 칸을 고르고, 아래에서 놓을 기물을 누르세요.',
                     '백(나)은 1~2줄, 흑(봇)은 7~8줄. 킹은 양쪽 다 하나씩.']:
            s.blit(self.text(self.f, line, TEXT), (x0, y))
            y += 26
        y += 12
        color = can_place(self.place_sel[1]) if self.place_sel else 'w'
        side = '백' if color == 'w' else '흑'
        where = f'{"abcdefgh"[self.place_sel[0]]}{self.place_sel[1] + 1} ({side})' if self.place_sel else '칸을 먼저 고르세요'
        s.blit(self.text(self.f, f'고른 칸: {where}', SUB), (x0, y))
        y += 34
        cell = 70
        kinds = self.place_kinds()
        per_row = w // cell
        for i, k in enumerate(kinds):
            r = pygame.Rect(x0 + (i % per_row) * cell, y + (i // per_row) * cell, cell - 6, cell - 6)
            pygame.draw.rect(s, (205, 190, 160) if color == 'w' else (120, 95, 75), r, border_radius=6)
            self.draw_piece(Piece(color, k, False), r, self.place_types)
            self.buttons.append((r, lambda k=k: self.put(k)))
        y += ((len(kinds) + per_row - 1) // per_row) * cell + 6
        right = self.button(x0, y, '칸 비우기', lambda: self.put(None))
        self.button(right + 10, y, '공식 배치로 되돌리기', self.reset_layout)
        y += 50
        if self.place_msg:
            for ln in self.wrapped(self.place_msg, w):
                s.blit(self.text(self.f, ln, HIL), (x0, y))
                y += 24
        self.button(W - 200, H - 56, '게임 시작 →', self.start_custom_game, w=180)

    # -- 입력 -------------------------------------------------------------------
    def handle(self, e):
        if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            self.click(e.pos)
        elif e.type == pygame.MOUSEWHEEL:
            self.scroll = max(0, self.scroll + e.y * 2)
        elif self.mode in ('make', 'place'):
            if e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE:
                self.close_maker() if self.mode == 'make' else self.back_to_maker()
        elif e.type == pygame.TEXTEDITING:
            self.composing = e.text
        elif e.type == pygame.TEXTINPUT:
            self.composing = ''
            self.input += e.text
        elif e.type == pygame.KEYDOWN:
            ctrl = e.mod & pygame.KMOD_CTRL
            if e.key == pygame.K_ESCAPE:
                return False
            if e.key == pygame.K_RETURN:
                self.send()
            elif e.key == pygame.K_BACKSPACE and not self.composing:
                self.input = self.input[:-1]
            elif e.key == pygame.K_z and ctrl:
                self.undo()
            elif e.key == pygame.K_F1:
                self.input = '힌트'
                self.send()
            elif e.key == pygame.K_F2:
                self.input = '위협?'
                self.send()
            elif e.key == pygame.K_F3:
                self.input = '무슨 오프닝이야?'
                self.send()
            elif e.key == pygame.K_F5 and not self.busy:
                self.new_game()
        return True


def main():
    pygame.init()
    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption('Chess Tutor - 커스텀 체스 강사')
    pygame.key.start_text_input()
    app = App(screen)
    clock = pygame.time.Clock()
    running = True
    while running:
        for e in pygame.event.get():
            if e.type == pygame.QUIT or not app.handle(e):
                running = False
        app.poll()
        app.draw()
        clock.tick(60)
    pygame.quit()


if __name__ == '__main__':
    main()
