"""
gui.py — pygame 화면: 기물 제작 → 배치 → 게임(백 또는 흑으로 봇과 대전 / 2인 대전) + 설명봇 채팅

조작: 기물 클릭 → 칸 클릭으로 두기, 채팅창 아래 질문 버튼
      [무르기] [새 게임] 버튼 (새 게임 = 기물 제작 화면으로) · Ctrl+Z 무르기 · ESC 끝내기
설명봇 평가·봇 계산은 작업 스레드에서 처리한다 (화면 멈춤 방지).
"""
import queue
import threading

import pygame

from chess_tutor.board import Board, Piece
from chess_tutor.coach import Coach
from chess_tutor.engine import piece_values
from chess_tutor.explain import score_text
from chess_tutor.opening import find_move
from chess_tutor.maker import (ORIGIN, Draft, clean_rows, layout_problem, load_custom, next_slot,
                               save_custom, set_square, standard_rows)
from chess_tutor.pieces import load_pieces, parse_piece
from chess_tutor.settings import load_settings

W, H = 1200, 760
SQ = 76
BX, BY = 40, 56
PANEL_X = BX + SQ * 8 + 36
LIGHT, DARK = (238, 222, 190), (181, 136, 99)
BG, TEXT, SUB = (24, 26, 34), (235, 235, 240), (150, 155, 170)
HIL, MOVE_DOT, LAST = (246, 214, 92), (40, 40, 40), (205, 210, 120)
GLYPH = {'K': '♚', 'Q': '♛', 'R': '♜', 'B': '♝', 'N': '♞', 'P': '♟'}
BOARD_EDGE, CHECK_RED, ARROW = (52, 30, 14), (226, 58, 46), (255, 170, 0, 190)
CHAT_BG, BUBBLE_ME, BUBBLE_TUTOR, BUBBLE_BOT = (30, 33, 43), (58, 66, 92), (36, 72, 62), (78, 66, 46)
LEAP_COLOR, SLIDE_COLOR = (70, 170, 90), (70, 120, 220)
BUTTON, BUTTON_TEXT = (60, 66, 86), (235, 235, 240)
ON_COLOR, OFF_COLOR = (80, 170, 110), (90, 94, 110)
NEW_GAME = ((214, 116, 110), (255, 255, 255))     # 새 게임: 옅은 붉은 버튼, 흰 글씨
LIST_BOX, CARD, CARD_SEL, EMPTY_TEXT = (34, 37, 48), (46, 50, 64), (66, 74, 100), (205, 208, 215)
PLACE_BOX, PLACE_EDGE, PLACE_MSG = (214, 184, 140), (92, 58, 32), (140, 30, 20)
MENU, MENU_EDGE = (44, 46, 54), (78, 82, 94)
PREVIEW_BG, CAPTURE_COLOR = (88, 90, 98), (210, 70, 60)
SIDE = {'w': '백', 'b': '흑'}


def square_rect(x, y, flip=False):
    """판의 (열 x, 줄 y) 칸이 화면에서 차지하는 사각형 (y=0이 1번째 줄, flip이면 흑이 아래)"""
    if flip:
        return pygame.Rect(BX + (7 - x) * SQ, BY + y * SQ, SQ, SQ)
    return pygame.Rect(BX + x * SQ, BY + (7 - y) * SQ, SQ, SQ)


def square_at(pos, flip=False):
    """화면 좌표 → (x, y), 판 밖이면 None"""
    col, row = (pos[0] - BX) // SQ, (pos[1] - BY) // SQ
    if not (0 <= col < 8 and 0 <= row < 8):
        return None
    return (7 - col, row) if flip else (col, 7 - row)


def font(size, bold=False, names='malgungothic,applesdgothicneo,nanumgothic,notosanscjkkr,notosanssc,notosanscjksc'):
    return pygame.font.SysFont(names, size, bold=bold)


def lighten(c, t):
    """색 c를 t(0~1)만큼 흰색 쪽으로"""
    return tuple(int(v + (255 - v) * t) for v in c)


def wrap(text, f, width):
    """줄바꿈: 띄어쓰기에서 끊고, 한 단어가 너무 길면 글자 단위로"""
    out = []
    for para in text.split('\n'):
        line = ''
        for word in para.split(' '):
            cand = f'{line} {word}' if line else word
            if f.size(cand)[0] <= width:
                line = cand
                continue
            if line:
                out.append(line)
            line = ''
            for ch in word:                               # 긴 단어(URL 등)는 글자 단위
                if f.size(line + ch)[0] > width and line:
                    out.append(line)
                    line = ''
                line += ch
        out.append(line)
    return out


class App:
    def __init__(self, screen):
        self.screen = screen
        self.settings = load_settings()
        self.f = font(18)
        self.f_small = font(14)
        self.f_title = font(22, bold=True)
        self.f_bold = font(18, bold=True)
        self.f_piece = font(22)
        self.f_glyph = pygame.font.SysFont('segoeuisymbol,dejavusans,notosanssymbols2', int(SQ * 0.74))
        self.has_glyphs = self.f_glyph.size(GLYPH['K'])[0] > 10      # 체스 기호 글꼴 지원 여부
        self.types = load_pieces()
        self.jobs = queue.Queue()
        self.results = queue.Queue()
        threading.Thread(target=self.worker, daemon=True).start()
        self.mode = 'play'                 # 'play' 게임 / 'make' 기물 제작 / 'place' 배치
        self.layout = None                 # 내 배치 (None이면 공식 체스)
        self.pvp = False                   # True: 2인 대전 (봇 없음)
        self.player = 'w'                  # 봇전에서 내 색
        self.buttons = []                  # (영역, 할 일), 매 프레임 새로 만듦
        self.mouse = (-1, -1)              # 커서 위치 (그릴 때마다 갱신)
        self.hover = {}                    # 이름 → 커서가 올라간 정도 0~1 (부드럽게 바뀜)
        self.list_y = {}                   # 만든 기물 목록: 글자 → 지금 그려지는 y (위로 올라가는 움직임)
        self.hand = False                  # 손가락 커서 여부
        self.bot_menu = False              # 배치 화면의 [봇 대전] 진영 선택 메뉴
        self.promo = []                    # 승진 고르는 중이면 후보 수들
        self.preview = None                # 우클릭한 기물의 행마 미리보기 (글자, 색, 위치, 기물 종류표)
        self.palette_color = 'w'           # 배치 화면 기물 선택 칸의 색
        self.palette_cells = []            # 기물 선택 칸에 보이는 (영역, 글자) — 그릴 때 계산
        self.scrolls = {'pieces': 0, 'chat': 0}    # 스크롤 위치 (위에서부터 픽셀): 만든 기물 목록, 채팅
        self.bars = {}                     # 이름 → (보이는 영역, 스크롤 줄, 손잡이, 최대 스크롤) — 그릴 때 계산
        self.drag = None                   # 손잡이를 끄는 중이면 (이름, 시작 마우스 y, 시작 스크롤)
        self.chat_stick = True             # 채팅이 맨 아래(최신)를 따라가는지
        self.chat_focus = None             # 다음 그림에서 첫 줄이 보이게 할 채팅 번호
        self.text_cache = {}               # (글꼴, 글자, 색) → 그림
        self.bubble_cache = {}             # (글자, 폭) → (줄들, 말풍선 폭)
        self.arrow_layer = pygame.Surface((W, H), pygame.SRCALPHA)   # 화살표용 투명 층 (다시 씀)
        self.state_cache = (None, None)    # (판 상태, (체크인지, 결과))
        self.started = False               # 첫 게임 시작 여부
        self.new_game()
        self.open_maker()
        self.maker_msg = ('먼저 커스텀 기물을 만들어 보세요. 만들지 않고 [배치하기]로 넘어가면 '
                          '공식 체스 기물로 배치할 수 있어요.')

    # -- 게임 -------------------------------------------------------------------
    def new_game(self):
        if self.layout:
            self.board = Board({'name': '내 배치', 'rows': self.layout}, self.types)
        else:
            self.board = Board('standard', self.types)
        self.coach = Coach(self.types, self.settings)
        self.selected = None
        self.targets = []
        self.promo = []
        self.busy = False
        self.chat = []
        self.chat_boards = {}                            # 채팅 번호 → 오프닝 애니메이션 장면들
        self.chat_stick, self.chat_focus = True, None
        self.announced = None                            # 게임 끝 안내를 한 수 번호
        self.bubble_cache.clear()
        who = '2인 대전, 백부터 번갈아 둬요' if self.pvp else f'봇과 대전, 당신은 {SIDE[self.player]}이에요'
        self.say(f'새 게임: {self.board.variant_name} · {who}. 궁금한 건 아래 버튼으로 물어보세요.')
        if not self.pvp and self.board.turn != self.player:     # 내가 흑이면 봇이 먼저 둠
            self.submit('bot', self.board.copy())

    def flipped(self):
        """봇전에서 흑을 골랐으면 판을 뒤집어 그림"""
        return self.mode == 'play' and not self.pvp and self.player == 'b'

    def ease(self, key, on):
        """커서가 올라간 정도 0~1을 프레임마다 조금씩 목표로 옮김"""
        t = self.hover.get(key, 0.0)
        t += ((1.0 if on else 0.0) - t) * 0.35
        t = 1.0 if t > 0.99 else 0.0 if t < 0.01 else t
        self.hover[key] = t
        return t

    def text(self, f, s, color):
        """글자 그림 (같은 글자는 다시 그리지 않음)"""
        key = (id(f), s, color)
        surf = self.text_cache.get(key)
        if surf is None:
            if len(self.text_cache) > 3000:            # 캐시 크기 제한
                self.text_cache.clear()
            surf = self.text_cache[key] = f.render(s, True, color)
        return surf

    def game_state(self):
        """(체크 여부, outcome), 판이 바뀔 때만 다시 계산"""
        b = self.board
        key = (id(b), tuple(b.keys), b.halfmove, b.turn)
        if self.state_cache[0] != key:
            self.state_cache = (key, (b.in_check(), b.outcome()))
        return self.state_cache[1]

    def say(self, text, who='설명봇'):
        """채팅에 추가. 여러 줄짜리 설명봇 답은 첫 줄부터 보이게"""
        self.chat.append((who, text))
        if who == '설명봇' and text.count('\n') >= 4 and self.chat_focus is None:
            self.chat_focus = len(self.chat) - 1

    def me(self):
        """채팅에서 지금 차례 사람의 이름"""
        return SIDE[self.board.turn] if self.pvp else '나'

    def worker(self):
        """뒤에서 무거운 계산"""
        while True:
            kind, args = self.jobs.get()
            try:
                if kind == 'move':
                    before, move = args
                    if self.settings['auto_explain']:              # '기보 | 평가 · 점수'만, 설명은 물어보면
                        self.coach.explain_move(before, move)
                        f = self.coach.last_facts
                        side = f'{f["side"]} ' if self.pvp else ''
                        self.results.put(('say', f'{side}{f["move"]} | {f["verdict_text"]} · {score_text(f)}'))
                    after = before.copy()
                    after.push(move)
                    if not self.pvp and after.outcome() is None:
                        self.results.put(('bot', self.coach.bot_move(after)))
                elif kind == 'bot':
                    self.results.put(('bot', self.coach.bot_move(args)))
                elif kind == 'best':
                    self.results.put(('say', self.coach.best_text(args)))
                elif kind == 'opening':                           # 작은 판 애니메이션 + 오프닝 설명
                    family, card = self.coach.book.card(args)
                    if card:
                        self.results.put(('board', card['moves'][0].split()))
                    self.results.put(('say', self.coach.opening_answer(args)))
            except Exception as e:                       # 계산 오류 시 메시지로 표시
                self.results.put(('say', f'계산 중 오류: {e.__class__.__name__}: {e}'))
            self.results.put(('done', None))

    def submit(self, kind, args):
        self.busy = True
        self.jobs.put((kind, args))

    def poll(self):
        while not self.results.empty():
            kind, val = self.results.get()
            if kind == 'say':
                self.say(val)
            elif kind == 'board':
                self.chat_boards[len(self.chat)] = self.opening_frames(val)
                self.say('')
                self.chat_focus = len(self.chat) - 1     # 판부터 보이게
            elif kind == 'bot' and val is not None:
                text = self.board.move_text(val)
                self.board.push(val)
                self.say(text, who='봇')
                self.announce_outcome()
            elif kind == 'done':
                self.busy = self.jobs.qsize() > 0
                self.announce_outcome()                  # 평가('기보 | 평가 · 점수') 뒤에 게임 끝 안내

    def announce_outcome(self):
        """게임이 끝났으면 한 번만 안내"""
        res = self.game_state()[1]
        if res and self.announced != len(self.board.history):
            self.announced = len(self.board.history)
            kind, winner = res
            text = {'checkmate': '체크메이트', 'stalemate': '스테일메이트 (무승부)',
                    'fifty_moves': '50수 동안 잡거나 폰을 움직이지 않음 (무승부)',
                    'repetition': '같은 국면이 세 번 나옴 (무승부)',
                    'insufficient': '양쪽 다 체크메이트할 기물이 부족함 (무승부)'}[kind]
            if winner is None:
                who = ''
            elif self.pvp:
                who = f' — {SIDE[winner]}의 승리!'
            else:
                who = ' — 당신의 승리!' if winner == self.player else ' — 봇의 승리'
            self.say(f'게임 끝: {text}{who}  ([새 게임]으로 다시 시작)')

    def click(self, pos):
        if self.preview:                                      # 미리보기는 아무 데나 누르면 닫힘
            self.preview = None
            self.buttons = []                                 # 닫힌 창의 클릭 영역은 다음 그림까지 무시
            return
        if self.thumb_press(pos):
            return
        for rect, action in reversed(self.buttons):          # 나중에 그린(위에 있는) 것부터
            if rect.collidepoint(pos):
                if action != self.toggle_bot_menu:
                    self.bot_menu = False
                action()
                return
        if self.bot_menu or self.promo:                       # 메뉴 밖을 누르면 닫기만
            self.bot_menu, self.promo = False, []
            self.buttons = []
            return
        if self.mode == 'make':
            self.maker_click(pos)
            return
        if self.mode == 'place':
            self.place_click(pos)
            return
        if self.busy or (not self.pvp and self.board.turn != self.player) or self.game_state()[1]:
            return
        at = square_at(pos, self.flipped())
        if at is None:
            return
        s = at[1] * 8 + at[0]
        p = self.board.sq[s]
        if self.selected is not None and s in [m.to for m in self.targets]:
            moves = [m for m in self.targets if m.to == s]
            if len(moves) > 1:                                # 승진: 고르는 창을 띄움
                self.promo = moves
            else:
                self.play_move(moves[0])
        elif p is not None and p.color == self.board.turn:
            self.selected = s
            self.targets = [m for m in self.board.legal_moves() if m.frm == s]
        else:
            self.selected, self.targets = None, []

    def play_move(self, move):
        """내(또는 2인 대전의 지금 차례) 수를 두고 강사 평가·봇 응수를 맡김"""
        before = self.board.copy()
        auto = self.settings['auto_explain']
        if not auto:                                     # 자동 평가가 켜져 있으면 설명봇이 '기보 | 평가 · 점수'로 알려 줌
            self.say(self.board.move_text(move), who=self.me())
        self.board.push(move)
        self.selected, self.targets, self.promo = None, [], []
        self.buttons = []
        if not auto:
            self.announce_outcome()
        self.submit('move', (before, move))

    def undo(self):
        if self.busy or not self.board.history:
            return
        n = 1 if self.pvp or self.board.turn != self.player else 2     # 2인 대전이거나 봇이 안 뒀으면 한 수만
        if len(self.board.history) < n:
            return
        for _ in range(n):
            self.board.pop()
        self.announced = None
        self.coach.last_facts = None
        self.selected, self.targets = None, []
        if self.pvp:
            self.say(f'{SIDE[self.board.turn]}의 수를 물렀어요.')
        else:
            self.say('두 수를 물렀어요 (내 수 + 봇 수).' if n == 2 else '내 수를 물렀어요.')

    def why_label(self):
        f = self.coach.last_facts
        return '왜 좋은 수야?' if f['verdict'] in ('best', 'good', 'book') else '왜 안 좋은 수야?'

    def ask_why(self):
        self.say(self.why_label(), who=self.me())
        self.say(self.coach.why_text())

    def ask_best(self):
        self.say('현 상황에서 최적의 수는 뭐야?', who=self.me())
        self.submit('best', self.board.copy())

    def ask_opening(self):
        self.say(self.opening_label(), who=self.me())
        self.submit('opening', self.board.copy())

    def opening_card(self):
        """지나온 국면 중 아이디어 카드가 있는 오프닝 (확정된 오프닝), 없으면 None"""
        book = self.coach.book
        if self.board.variant_name != '표준 체스':
            return None
        if book.named is None:
            book.build()
        return book.card(self.board)[1]

    def opening_label(self):
        return f'{self.opening_card()["ko"]}에 대해서 설명해줘.'

    def opening_frames(self, moves):
        """오프닝 수순 애니메이션 장면들 [(칸 목록, 마지막 수, 글자)]"""
        b = Board('standard', load_pieces(custom=False))
        frames = [(list(b.sq), None, '시작')]
        for uci in moves:
            m = find_move(b, uci)
            text = ('백 ' if b.turn == 'w' else '흑 ') + b.move_text(m)
            b.push(m)
            frames.append((list(b.sq), m, text))
        return frames

    def toggle_explain(self):
        """내 수 자동 평가 켜기/끄기"""
        self.settings['auto_explain'] = not self.settings['auto_explain']

    def captured_points(self):
        """색별로 잡은 기물 점수 합계 {'w': 점수, 'b': 점수}"""
        points = {'w': 0.0, 'b': 0.0}
        for _, captured, p, _ in self.board.history:
            if captured:
                points[p.color] += self.coach.engine.values[captured.kind]
        return points

    # -- 그리기 -----------------------------------------------------------------
    def draw_grid(self, square_color, inside):
        """체스판 공통: 칸 색 square_color(x, y, 기본색), 칸 안 그리기 inside(x, y, 사각형), 좌표 글자"""
        s = self.screen
        flip = self.flipped()
        pygame.draw.rect(s, BOARD_EDGE, (BX - 8, BY - 8, SQ * 8 + 16, SQ * 8 + 16), border_radius=6)   # 진한 갈색 테두리
        for y in range(8):
            for x in range(8):
                r = square_rect(x, y, flip)
                pygame.draw.rect(s, square_color(x, y, LIGHT if (x + y) % 2 else DARK), r)
                inside(x, y, r)
            num = self.text(self.f_small, str(y + 1), SUB)
            s.blit(num, num.get_rect(center=(BX - 22, square_rect(0, y, flip).centery)))
            col = self.text(self.f_small, 'abcdefgh'[y], SUB)
            s.blit(col, col.get_rect(center=(square_rect(y, 0, flip).centerx, BY + 8 * SQ + 20)))

    def draw_board(self):
        s = self.screen
        last = self.board.history[-1][0] if self.board.history else None
        b = self.board
        king = None
        if self.game_state()[0]:                          # 체크: 킹 칸을 빨갛게
            king = next((q for q in b.where[b.turn] if b.types[b.sq[q].kind].royal), None)

        def color(x, y, c):
            sqi = y * 8 + x
            if sqi == self.selected:
                return HIL
            if sqi == king:
                return tuple((a * 2 + r * 3) // 5 for a, r in zip(c, CHECK_RED))
            if last and sqi in (last.frm, last.to):
                return tuple((a + b) // 2 for a, b in zip(c, LAST))
            return c

        def inside(x, y, r):
            p = self.board.sq[y * 8 + x]
            if p:
                self.draw_piece(p, r)

        self.draw_grid(color, inside)
        if b.history:
            self.draw_last_arrow()
        for m in self.targets:
            r = square_rect(m.to % 8, m.to // 8, self.flipped())
            if self.board.sq[m.to]:
                pygame.draw.rect(s, (200, 60, 60), r, 4)
            else:
                pygame.draw.circle(s, MOVE_DOT, r.center, 10)
        if self.promo:
            self.draw_promo()

    def draw_last_arrow(self):
        """마지막 수를 화살표로 (나이트처럼 꺾이는 뛰기는 ㄱ자, 캐슬링은 킹 위·짝 기물 아래로 두 개)"""
        m, _, _, (_, _, partner) = self.board.history[-1]
        layer = self.arrow_layer
        layer.fill((0, 0, 0, 0))
        if m.flag == 'castle':
            shift = round(SQ * 0.18)
            self.arrow(layer, m.frm, m.to, -shift)
            self.arrow(layer, partner, (m.frm + m.to) // 2, shift)
        else:
            self.arrow(layer, m.frm, m.to)
        self.screen.blit(layer, (0, 0))

    def arrow(self, layer, frm, to, shift=0):
        """layer에 frm 칸 → to 칸 화살표 (shift: 화면 위아래로 비켜 그리기)"""
        flip = self.flipped()
        a = pygame.Vector2(square_rect(frm % 8, frm // 8, flip).center) + (0, shift)
        b = pygame.Vector2(square_rect(to % 8, to // 8, flip).center) + (0, shift)
        dx, dy = abs(to % 8 - frm % 8), abs(to // 8 - frm // 8)
        points = [a, b]
        if dx and dy and dx != dy:                        # 꺾이는 뛰기: 긴 쪽 먼저
            points = [a, pygame.Vector2(a.x, b.y) if dy > dx else pygame.Vector2(b.x, a.y), b]
        body, head_len, head_w = SQ * 0.16, SQ * 0.34, SQ * 0.40
        for i in range(len(points) - 1):
            p, q = points[i], points[i + 1]
            d = (q - p).normalize()
            if i == len(points) - 2:
                q = q - d * head_len
            n = pygame.Vector2(-d.y, d.x) * body / 2
            pygame.draw.polygon(layer, ARROW, [p + n, q + n, q - n, p - n])
            if i:
                pygame.draw.circle(layer, ARROW, p, body / 2)
        p, q = points[-2], points[-1]
        d = (q - p).normalize()
        n = pygame.Vector2(-d.y, d.x) * head_w / 2
        base = q - d * head_len
        pygame.draw.polygon(layer, ARROW, [q, base + n, base - n])

    def draw_scores(self):
        """판 왼쪽 위(위쪽 진영)·오른쪽 아래(아래쪽 진영)에 잡은 기물과 점수"""
        s = self.screen
        top = 'w' if self.flipped() else 'b'
        caught = {'w': [], 'b': []}
        for _, captured, p, _ in self.board.history:
            if captured:
                caught[p.color].append(captured)
        pts = self.captured_points()
        bw = 280
        for color, r in ((top, pygame.Rect(BX - 8, 8, bw, 38)),
                         ('w' if top == 'b' else 'b', pygame.Rect(BX + SQ * 8 + 8 - bw, H - 50, bw, 38))):
            pygame.draw.rect(s, (40, 43, 55), r, border_radius=8)
            pygame.draw.circle(s, (245, 245, 245) if color == 'w' else (20, 20, 20), (r.x + 18, r.centery), 8)
            pygame.draw.circle(s, SUB, (r.x + 18, r.centery), 8, 1)
            s.blit(self.text(self.f_bold, SIDE[color], TEXT), (r.x + 32, r.y + 7))
            score = self.text(self.f_bold, f'{pts[color]:.1f}점', TEXT)
            s.blit(score, score.get_rect(midright=(r.right - 12, r.centery)))
            x, room = r.x + 62, r.right - 12 - score.get_width() - 8
            pieces = sorted(caught[color], key=lambda q: -self.coach.engine.values[q.kind])
            for i, q in enumerate(pieces):                # 잡은 기물 (넘치면 +개수)
                if x + 22 > room:
                    s.blit(self.text(self.f_small, f'+{len(pieces) - i}', SUB), (x, r.y + 10))
                    break
                self.draw_piece(q, pygame.Rect(x, r.y + 8, 22, 22))
                x += 20

    def draw_promo(self):
        """승진할 기물 고르기: 도착 칸부터 판 안쪽으로 후보를 세로로 보여 줌"""
        s = self.screen
        dim = pygame.Surface((SQ * 8, SQ * 8), pygame.SRCALPHA)
        dim.fill((0, 0, 0, 120))
        s.blit(dim, (BX, BY))
        to = self.promo[0].to
        x, y = to % 8, to // 8
        step = -1 if y == 7 else 1
        color = self.board.turn
        for i, m in enumerate(self.promo[:8]):
            r = square_rect(x, y + step * i, self.flipped())
            h = self.ease(('promo', m.promo), r.collidepoint(self.mouse))
            pygame.draw.rect(s, lighten((236, 236, 240), 0.6 * h), r.inflate(-4, -4), border_radius=10)
            pygame.draw.rect(s, PLACE_EDGE, r.inflate(-4, -4), 2, border_radius=10)
            self.draw_piece(Piece(color, m.promo, True), r)
            self.buttons.append((r, lambda m=m: self.play_move(m)))

    def draw_piece(self, p, r, types=None):
        if r.w < SQ - 26:                                 # 작은 칸: 판 크기로 그린 뒤 줄여서 붙임
            key = ('piece', p.color, p.kind, r.w, id(types or self.types))
            if key not in self.text_cache:
                big = pygame.Surface((SQ, SQ), pygame.SRCALPHA)
                screen, self.screen = self.screen, big
                self.draw_piece(p, big.get_rect(), types)
                self.screen = screen
                self.text_cache[key] = pygame.transform.smoothscale(big, (r.w, r.h))
            self.screen.blit(self.text_cache[key], r)
            return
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

    def button(self, x, y, label, action, w=None, enabled=True, colors=None):
        """버튼을 그리고 클릭 영역을 등록, 오른쪽 끝 x를 돌려줌
        (커서를 올리면 밝아지고 커짐, enabled=False면 흐리게, colors=(배경, 글자)로 색 지정)"""
        bg, fg = colors or (BUTTON, BUTTON_TEXT)
        t = self.text(self.f, label, fg if enabled else SUB)
        r = pygame.Rect(x, y, w or t.get_width() + 24, 36)
        if enabled:
            h = self.ease(('button', label), r.collidepoint(self.mouse))
            fill = lighten(bg, 0.18 * h) if bg[0] < 128 else tuple(int(v * (1 - 0.12 * h)) for v in bg)  # 밝은 버튼은 살짝 어둡게
            pygame.draw.rect(self.screen, fill, r.inflate(round(8 * h), round(4 * h)), border_radius=6)
            self.buttons.append((r, action))
        else:
            pygame.draw.rect(self.screen, (44, 48, 62), r, border_radius=6)
        self.screen.blit(t, t.get_rect(center=r.center))
        return r.right

    def switch(self, x, y, label, on, action):
        """토글 스위치를 그리고 클릭 영역을 등록, 오른쪽 끝 x를 돌려줌"""
        t = self.text(self.f_small, label, TEXT)
        self.screen.blit(t, (x, y + 3))
        r = pygame.Rect(x + t.get_width() + 8, y, 44, 24)
        h = self.ease(('switch', label), pygame.Rect(x, y, r.right - x, 24).collidepoint(self.mouse))
        pygame.draw.rect(self.screen, lighten(ON_COLOR if on else OFF_COLOR, 0.2 * h), r, border_radius=12)
        pygame.draw.circle(self.screen, (245, 245, 245), (r.right - 12 if on else r.x + 12, r.centery), 9)
        self.buttons.append((pygame.Rect(x, y, r.right - x, 24), action))
        return r.right

    def draw_panel(self):
        s = self.screen
        x0, w = PANEL_X, W - PANEL_X - 20
        mode = '2인 대전' if self.pvp else '봇과 대전'
        s.blit(self.text(self.f_title, f'설명봇 · {self.board.variant_name} · {mode}', TEXT), (x0, 12))
        self.switch(x0, 46, '자동 평가', self.settings['auto_explain'], self.toggle_explain)
        self.draw_chat(pygame.Rect(x0, 80, w, H - 118 - 80))
        if self.busy:
            state = '계산 중...'
        elif self.pvp:
            state = f'{SIDE[self.board.turn]} 차례'
        else:
            state = f'당신 차례 ({SIDE[self.player]})' if self.board.turn == self.player else '봇 차례'
        check, result = self.game_state()
        if check and not result:
            state += ' · 체크!'
        s.blit(self.text(self.f_small, state, TEXT), (x0, H - 108))
        half = (w - 10) // 2                                  # 무르기 / 새 게임 (5:5)
        self.button(x0, H - 80, '무르기', self.undo, w=half, enabled=not self.busy and bool(self.board.history))
        self.button(x0 + half + 10, H - 80, '새 게임', self.open_maker, w=half, enabled=not self.busy,
                    colors=NEW_GAME)

    def quick_questions(self):
        """채팅창 아래 질문 버튼들 [(글자, 할 일)]"""
        if self.game_state()[1]:
            return []
        out = []
        if self.coach.last_facts:
            out.append((self.why_label(), self.ask_why))
        out.append(('현 상황에서 최적의 수는 뭐야?', self.ask_best))
        if self.opening_card():
            out.append((self.opening_label(), self.ask_opening))
        return out

    def chat_layout(self, width):
        """채팅 말풍선 배치 → ([(번호, 누가, 위치 y, 말풍선 폭, 높이, 이름표 여부, 줄들)], 전체 높이)"""
        items, y, prev = [], 0, None
        limit = int(width * 0.82)
        for i, (who, text) in enumerate(self.chat):
            label = who != prev
            if i in self.chat_boards:
                lines, bw, bh = [], 8 * 22 + 20, 8 * 22 + 20 + 24
            else:
                key = (text, limit)
                if key not in self.bubble_cache:              # 줄바꿈·폭은 글자마다 한 번만 계산
                    lines = wrap(text, self.f, limit - 24)
                    self.bubble_cache[key] = (lines, min(limit, max(self.f.size(ln)[0] for ln in lines) + 24))
                lines, bw = self.bubble_cache[key]
                bh = len(lines) * 22 + 14
            h = (20 if label else 0) + bh
            items.append((i, who, y, bw, bh, label, lines))
            y += h + 8
            prev = who
        return items, y

    def draw_chat(self, box):
        """메신저처럼: 나(사람)는 왼쪽, 설명봇·봇은 오른쪽 말풍선. 아래에 질문 버튼, 오른쪽에 스크롤 바"""
        s = self.screen
        pygame.draw.rect(s, CHAT_BG, box, border_radius=10)
        questions = [] if self.busy else self.quick_questions()
        by = box.bottom - 10 - 40 * len(questions)
        for label, action in questions:                   # 긴 질문 버튼
            self.button(box.x + 10, by, label, action, w=box.w - 20)
            by += 40
        view = pygame.Rect(box.x + 12, box.y + 10, box.w - 24 - 14,
                           box.bottom - 10 - 40 * len(questions) - 8 - (box.y + 10))
        items, content = self.chat_layout(view.w)
        if self.chat_focus is not None:                   # 긴 답은 첫 줄부터
            i = next((it for it in items if it[0] == self.chat_focus), None)
            if i:
                self.scrolls['chat'] = i[2]
                self.chat_stick = False
            self.chat_focus = None
        if self.chat_stick:
            self.scrolls['chat'] = content
        top = self.scrollbar('chat', view, content, (44, 48, 62), (96, 104, 128))
        if self.scrolls['chat'] >= max(0, content - view.h):
            self.chat_stick = True
        s.set_clip(view)
        for i, who, y, bw, bh, label, lines in items:
            y = view.y + y - top
            if y > view.bottom or y + bh + 20 < view.y:
                continue
            left = who not in ('설명봇', '봇')
            x = view.x if left else view.right - bw
            if label:
                name = self.text(self.f_small, who, SUB)
                s.blit(name, (x + 4, y) if left else (view.right - name.get_width() - 4, y))
                y += 20
            fill = BUBBLE_ME if left else BUBBLE_TUTOR if who == '설명봇' else BUBBLE_BOT
            pygame.draw.rect(s, fill, (x, y, bw, bh), border_radius=12)
            if i in self.chat_boards:
                self.draw_mini_board(self.chat_boards[i], x + 10, y + 10)
            for k, ln in enumerate(lines):
                color = HIL if ln.startswith('[') and ln.endswith(']') else TEXT     # [왜?] 같은 제목은 강조
                s.blit(self.text(self.f, ln, color), (x + 12, y + 7 + k * 22))
        s.set_clip(None)

    def draw_mini_board(self, frames, x, y):
        """채팅 안 작은 판: 오프닝 수순을 한 수씩 (끝에서 잠깐 멈췄다 처음부터)"""
        s = self.screen
        c = 22
        step = pygame.time.get_ticks() // 900 % (len(frames) + 2)
        sq, last, text = frames[min(step, len(frames) - 1)]
        for row in range(8):
            for col in range(8):
                i = (7 - row) * 8 + col
                r = pygame.Rect(x + col * c, y + row * c, c, c)
                base = LIGHT if (row + col) % 2 == 0 else DARK
                if last and i in (last.frm, last.to):
                    base = tuple((a + b) // 2 for a, b in zip(base, LAST))
                pygame.draw.rect(s, base, r)
                if sq[i]:
                    self.draw_piece(sq[i], r)
        caption = f'{min(step, len(frames) - 1)}/{len(frames) - 1}  {text}'
        s.blit(self.text(self.f_small, caption, TEXT), (x, y + 8 * c + 4))

    def scrollbar(self, name, view, content, track_color, thumb_color):
        """view 오른쪽 스크롤 바: 넘치지 않으면 손잡이가 꽉 참. 스크롤 위치를 0~최대로 맞춰 돌려줌"""
        top = max(0, content - view.h)
        pos = min(max(self.scrolls[name], 0), top)
        self.scrolls[name] = pos
        track = pygame.Rect(view.right + 6, view.y, 8, view.h)
        size = track.h if top == 0 else max(28, track.h * view.h // content)
        thumb = pygame.Rect(track.x, track.y + (track.h - size) * pos // max(top, 1), track.w, size)
        pygame.draw.rect(self.screen, track_color, track, border_radius=4)
        h = self.ease(('thumb', name), (self.drag or [None])[0] == name or bool(top and thumb.collidepoint(self.mouse)))
        pygame.draw.rect(self.screen, lighten(thumb_color, 0.25 * h), thumb, border_radius=4)
        self.bars[name] = (view, track, thumb, top)
        return pos

    def draw(self):
        self.mouse = pygame.mouse.get_pos() if pygame.mouse.get_focused() else (-1, -1)
        self.screen.fill(BG)
        self.buttons = []
        self.bars = {}
        if self.mode == 'make':
            self.draw_maker_board()
            self.draw_maker_panel()
        elif self.mode == 'place':
            self.draw_place_board()
            self.draw_place_panel()
        else:
            self.draw_board()
            self.draw_scores()
            self.draw_panel()
        if self.preview and self.mode == 'place':
            self.draw_preview()
        hand = any(r.collidepoint(self.mouse) for r, _ in self.buttons)
        if hand != self.hand:                    # 누를 수 있는 곳에서는 손가락 커서
            self.hand = hand
            try:
                pygame.mouse.set_cursor(pygame.SYSTEM_CURSOR_HAND if hand else pygame.SYSTEM_CURSOR_ARROW)
            except pygame.error:
                pass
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
        new = letter not in self.specs
        self.specs[letter] = self.draft.spec(name)
        save_custom(self.specs)
        if new:                                          # 새 기물이 목록에서 보이게 스크롤
            order = sorted(self.specs, key=lambda k: int(self.specs[k]['name'][1:]))
            self.scrolls['pieces'] = order.index(letter) * 40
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
            self.say('기물이 바뀌어서 새 게임을 시작했어요.')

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
        s.blit(self.text(self.f_title, '커스텀 기물 제작', TEXT), (x0, 12))
        if self.started:
            self.button(W - 190, 10, '게임으로 돌아가기', self.close_maker, w=170)
        self.button(W - 200, H - 56, '배치하기 →', self.open_place, w=180)
        y = 60
        for ln in wrap('판의 칸을 클릭해서 이 기물이 갈 수 있는 곳을 정하세요.', self.f_bold, w):
            s.blit(self.text(self.f_bold, ln, TEXT), (x0, y))
            y += 28
        for color, line in [(LEAP_COLOR, '그 칸으로 뛰기 (가로막혀도 됨)'),      # 초록 점 / 파란 점
                            (SLIDE_COLOR, '그 방향으로 막힐 때까지')]:
            pygame.draw.circle(s, color, (x0 + 8, y + 13), 7)
            s.blit(self.text(self.f_bold, line, color), (x0 + 24, y))
            y += 28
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
            for ln in wrap(self.maker_msg, self.f, w):
                s.blit(self.text(self.f, ln, HIL), (x0, y))
                y += 24
        y += 10
        box = pygame.Rect(x0, y, w, H - y - 76)
        pygame.draw.rect(s, LIST_BOX, box, border_radius=8)
        s.blit(self.text(self.f, '지금까지 만든 기물 (클릭해서 수정)', SUB), (x0 + 12, y + 10))
        view = pygame.Rect(x0 + 10, y + 42, w - 20 - 14, box.bottom - 10 - (y + 42))
        if not self.specs:
            t = self.text(self.f, '저장된 기물이 없어요', EMPTY_TEXT)
            s.blit(t, t.get_rect(center=view.center))
        pieces = sorted(self.specs.items(), key=lambda kv: int(kv[1]['name'][1:]))
        scroll = self.scrollbar('pieces', view, len(pieces) * 40 - 6, (44, 48, 62), (96, 104, 128))
        s.set_clip(view)
        for i, (letter, spec) in enumerate(pieces):
            y = i * 40                                       # 목록 안에서의 위치
            cy = self.list_y.get(letter, y)                  # 위 칸이 지워지면 한 칸씩 부드럽게 올라감
            cy = y if abs(cy - y) < 1 else cy + (y - cy) * 0.3
            self.list_y[letter] = cy
            r = pygame.Rect(view.x, view.y + round(cy) - scroll, view.w, 34)
            seen = r.clip(view)
            if not seen.h:
                continue
            h = self.ease(('card', letter), seen.collidepoint(self.mouse))
            base = CARD_SEL if self.editing and self.editing[0] == letter else CARD
            pygame.draw.rect(s, lighten(base, 0.14 * h), r.inflate(round(10 * h), round(4 * h)), border_radius=6)
            d = Draft.from_spec(spec)
            name = self.text(self.f_bold, spec['name'], TEXT)                    # 이름만 굵게
            s.blit(name, (r.x + 12, r.y + 5))
            info = f'뛰기 {len(d.leaps)}칸 · 미끄러지기 {len(d.slides)}방향'
            s.blit(self.text(self.f, info, TEXT), (r.x + 12 + name.get_width() + 14, r.y + 5))
            self.buttons.append((seen, lambda k=letter: self.edit(k)))
        s.set_clip(None)

    # -- 배치 -------------------------------------------------------------------
    def open_place(self):
        if not self.leave_maker_ok():
            return
        self.place_types = load_pieces()       # 만든 기물 포함
        self.place_rows = clean_rows(self.layout or standard_rows(), self.place_types)
        self.place_sel = set()                 # 고른 칸들 {(x, y)}
        self.place_msg = ''
        self.bot_menu = False
        self.preview = None
        self.mode = 'place'

    def back_to_maker(self):
        self.mode = 'make'
        self.preview = None

    def place_click(self, pos):
        """칸 고르기/풀기 (흑·백·빈칸 상관없이 여러 칸)"""
        at = square_at(pos)
        if at is None:
            return
        self.place_msg = ''
        self.place_sel ^= {at}

    def put(self, kind, color='w'):
        """고른 칸 모두에 color 쪽 kind 기물 놓기 (kind가 None이면 비우기)"""
        if not self.place_sel:
            self.place_msg = '먼저 판에서 칸을 고르세요.'
            return
        for x, y in self.place_sel:
            self.place_rows = set_square(self.place_rows, x, y, kind, color)
        n = len(self.place_sel)
        self.place_msg = f'{n}칸을 비웠어요.' if kind is None else f'{n}칸에 놓았어요.'
        self.place_sel = set()

    def reset_layout(self):
        self.place_rows = standard_rows()
        self.place_sel = set()
        self.place_msg = '공식 체스 배치로 되돌렸어요.'

    def toggle_bot_menu(self):
        self.bot_menu = not self.bot_menu

    def start_custom_game(self, pvp=False, player='w'):
        """배치를 확인하고 게임 시작 (pvp=True면 2인 대전, player는 봇전에서 내 색)"""
        self.bot_menu, self.preview = False, None
        problem = layout_problem(self.place_rows, self.place_types)
        if problem:
            self.place_msg = problem
            return
        self.types = self.place_types
        self.layout = None if self.place_rows == standard_rows() else self.place_rows
        self.mode = 'play'
        self.pvp = pvp
        self.player = player
        self.started = True
        self.new_game()

    def start_black_game(self):
        self.start_custom_game(player='b')

    def start_pvp_game(self):
        self.start_custom_game(pvp=True)

    def place_kinds(self):
        """팔레트 순서: 표준 기물, 그다음 C1, C2, ..."""
        std = [k for k in 'KQRBNP' if k in self.place_types]
        custom = sorted((k for k in self.place_types if k not in std),
                        key=lambda k: int(self.place_types[k].name[1:]))
        return std + custom

    def draw_place_board(self):
        def color(x, y, c):
            return tuple((a + b) // 2 for a, b in zip(c, HIL)) if (x, y) in self.place_sel else c

        def inside(x, y, r):
            ch = self.place_rows[7 - y][x]
            if ch != '.':
                self.draw_piece(Piece('w' if ch.isupper() else 'b', ch.upper(), False), r, self.place_types)
            if (x, y) in self.place_sel:
                pygame.draw.rect(self.screen, HIL, r, 3)

        self.draw_grid(color, inside)

    def draw_place_panel(self):
        s = self.screen
        x0, w = PANEL_X, W - PANEL_X - 20
        s.blit(self.text(self.f_title, '기물 배치', TEXT), (x0, 12))
        self.button(W - 190, 10, '← 기물 제작', self.back_to_maker, w=170)
        y = 60
        for ln in wrap('원하는 칸을 선택하고 원하는 동작을 밑에서 수행하세요.', self.f_bold, w):
            s.blit(self.text(self.f_bold, ln, TEXT), (x0, y))
            y += 28
        s.blit(self.text(self.f, '(우클릭 시 각 기물의 행마법을 볼 수 있습니다.)', SUB), (x0, y))
        y += 26
        # 동작 칸: 설명 밑 ~ 대전 버튼 위 (고정 크기)
        box = pygame.Rect(x0, y + 8, w, H - 72 - (y + 8))
        pygame.draw.rect(s, PLACE_BOX, box, border_radius=10)
        pygame.draw.rect(s, PLACE_EDGE, box, 4, border_radius=10)
        bx, by, bw = box.x + 16, box.y + 14, box.w - 32
        right = self.button(bx, by, '칸 비우기', lambda: self.put(None), enabled=bool(self.place_sel))
        right = self.button(right + 10, by, '공식 배치로 되돌리기', self.reset_layout)
        white = self.palette_color == 'w'                     # 흑백 토글: 흰 버튼·검은 글씨 / 검은 버튼·흰 글씨
        self.button(right + 10, by, '백 기물' if white else '흑 기물', self.toggle_palette,
                    colors=((240, 240, 240), (20, 20, 20)) if white else ((20, 20, 20), (240, 240, 240)))
        by += 52
        lines = wrap(self.place_msg, self.f, bw) if self.place_msg else []
        view = pygame.Rect(bx, by, bw, box.bottom - 14 - by - (24 * len(lines) + 6 if lines else 0))
        self.draw_palette(view)
        ty = view.bottom + 6
        for ln in lines:
            s.blit(self.text(self.f, ln, PLACE_MSG), (bx, ty))
            ty += 24
        # 대전 버튼 (+ 진영 선택 메뉴)
        bot = pygame.Rect(x0, H - 56, 180, 36)
        self.button(bot.x, bot.y, '봇 대전 →', self.toggle_bot_menu, w=bot.w)
        self.button(bot.right + 10, bot.y, '2인 대전 →', self.start_pvp_game, w=180)
        if self.bot_menu:
            self.draw_menu(bot, [('흑 진영 선택', self.start_black_game), ('백 진영 선택', self.start_custom_game)])

    def toggle_palette(self):
        self.palette_color = 'b' if self.palette_color == 'w' else 'w'

    def draw_palette(self, view):
        """기물 선택 칸 (표준 6개 + 커스텀 최대 20개라 스크롤 없이 다 들어감)"""
        s = self.screen
        kinds = self.place_kinds()
        cell = 64
        per_row = max(1, (view.w + 6) // cell)
        self.palette_cells = []
        for i, k in enumerate(kinds):
            r = pygame.Rect(view.x + (i % per_row) * cell, view.y + (i // per_row) * cell, cell - 6, cell - 6)
            h = self.ease(('palette', k), r.collidepoint(self.mouse))
            base = (243, 232, 210) if self.palette_color == 'w' else (110, 80, 55)
            pygame.draw.rect(s, lighten(base, 0.3 * h), r.inflate(round(6 * h), round(6 * h)), border_radius=6)
            self.draw_piece(Piece(self.palette_color, k, False), r, self.place_types)
            self.buttons.append((r, lambda k=k: self.put(k, self.palette_color)))
            self.palette_cells.append((r, k))

    def thumb_press(self, pos):
        """스크롤 바를 누르면: 손잡이는 끌기 시작, 빈 곳은 한 화면씩 이동 (처리했으면 True)"""
        for name, (view, track, thumb, top) in self.bars.items():
            if not track.collidepoint(pos):
                continue
            if top and thumb.collidepoint(pos):
                self.drag = (name, pos[1], self.scrolls[name])
            elif top:
                self.scrolls[name] += view.h if pos[1] > thumb.bottom else -view.h
            if name == 'chat':
                self.chat_stick = False
            return True
        return False

    def thumb_drag(self, y):
        name, start_y, start_scroll = self.drag
        if name not in self.bars:
            return
        view, track, thumb, top = self.bars[name]
        self.scrolls[name] = start_scroll + (y - start_y) * top // max(1, track.h - thumb.h)
        if name == 'chat':
            self.chat_stick = False

    def right_click(self, pos):
        """배치 화면에서 기물을 우클릭하면 행마 미리보기"""
        self.preview = None
        if self.mode != 'place':
            return
        for rect, kind in self.palette_cells:                # 기물 선택 칸의 기물
            if rect.collidepoint(pos):
                self.preview = (kind, self.palette_color, pos)
                return
        at = square_at(pos)                                   # 판 위의 기물
        if at:
            ch = self.place_rows[7 - at[1]][at[0]]
            if ch != '.':
                self.preview = (ch.upper(), 'w' if ch.isupper() else 'b', pos)

    def draw_preview(self):
        """커서 위쪽에 회색 상자 + 작은 체스판으로 기물의 행마 보여 주기"""
        kind, color, pos = self.preview
        t = self.place_types[kind]
        s = self.screen
        n, c = 9, 20                                          # 9×9 칸, 칸 크기
        legend = [(LEAP_COLOR, 0, '뛰기'), (SLIDE_COLOR, 0, '미끄러지기'),       # (색, 테두리 두께, 뜻)
                  (TEXT, 2, '이동만'), (CAPTURE_COLOR, 0, '잡을 때만')]
        w, h = n * c + 24, n * c + 48 + 20 * 2 + 8
        x = min(max(pos[0] - w // 2, 8), W - w - 8)
        y = pos[1] - h - 14 if pos[1] - h - 14 >= 8 else pos[1] + 18
        box = pygame.Rect(x, y, w, h)
        pygame.draw.rect(s, PREVIEW_BG, box, border_radius=10)
        pygame.draw.rect(s, (130, 133, 142), box, 1, border_radius=10)
        title = self.text(self.f_bold, f'{t.name} ({SIDE[color]})', TEXT)
        s.blit(title, (x + 12, y + 8))
        gx, gy = x + 12, y + 40
        for i in range(n):
            for j in range(n):
                pygame.draw.rect(s, LIGHT if (i + j) % 2 == 0 else DARK, (gx + i * c, gy + j * c, c, c))
        mid = n // 2
        flip = -1 if color == 'b' else 1                      # 흑은 위아래가 뒤집힘
        for p in t.patterns:
            dx, dy = p.dx, p.dy * flip
            steps = 1 if p.kind == 'leap' else p.range
            for k in range(1, steps + 1):
                i, j = mid + dx * k, mid - dy * k
                if not (0 <= i < n and 0 <= j < n):
                    break
                center = (gx + i * c + c // 2, gy + j * c + c // 2)
                col = CAPTURE_COLOR if p.mode == 'capture' else LEAP_COLOR if p.kind == 'leap' else SLIDE_COLOR
                pygame.draw.circle(s, col, center, 6, 2 if p.mode == 'move' or p.first else 0)
        self.draw_piece(Piece(color, kind, False), pygame.Rect(gx + mid * c - 2, gy + mid * c - 2, c + 4, c + 4),
                        self.place_types)
        for i, (col, width, label) in enumerate(legend):     # 범례 2×2
            lx, ly = x + 12 + (i % 2) * (n * c // 2), gy + n * c + 8 + (i // 2) * 20
            pygame.draw.circle(s, col, (lx + 6, ly + 9), 5, width)
            s.blit(self.text(self.f_small, label, TEXT), (lx + 16, ly))

    def draw_menu(self, anchor, items):
        """anchor 버튼 바로 위에 뜨는 메뉴 (항목에 커서를 올리면 밝아짐)"""
        s = self.screen
        item_h = 40
        box = pygame.Rect(anchor.x, anchor.y - 10 - item_h * len(items) - 12, 220, item_h * len(items) + 12)
        pygame.draw.rect(s, MENU, box, border_radius=10)
        pygame.draw.rect(s, MENU_EDGE, box, 1, border_radius=10)
        for i, (label, action) in enumerate(items):
            r = pygame.Rect(box.x + 6, box.y + 6 + i * item_h, box.w - 12, item_h)
            h = self.ease(('menu', label), r.collidepoint(self.mouse))
            if h:
                pygame.draw.rect(s, lighten(MENU, 0.12 * h), r, border_radius=6)
            t = self.text(self.f, label, TEXT)
            s.blit(t, t.get_rect(midleft=(r.x + 14, r.centery)))
            self.buttons.append((r, action))

    # -- 입력 -------------------------------------------------------------------
    def handle(self, e):
        if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            self.click(e.pos)
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 3:
            self.right_click(e.pos)
        elif e.type == pygame.MOUSEBUTTONUP and e.button == 1:
            self.drag = None
        elif e.type == pygame.MOUSEMOTION and self.drag:
            self.thumb_drag(e.pos[1])
        elif e.type == pygame.MOUSEWHEEL:
            self.preview = None
            for name, (view, track, _, _) in self.bars.items():   # 커서 아래 영역 스크롤
                if view.collidepoint(self.mouse) or track.collidepoint(self.mouse):
                    self.scrolls[name] -= e.y * 40
                    if name == 'chat':
                        self.chat_stick = False
                    break
        elif self.mode in ('make', 'place'):
            if e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE:
                self.close_maker() if self.mode == 'make' else self.back_to_maker()
        elif e.type == pygame.KEYDOWN:
            if e.key == pygame.K_ESCAPE:
                if self.promo:
                    self.promo = []
                    return True
                return False
            if e.key == pygame.K_z and e.mod & pygame.KMOD_CTRL:
                self.undo()
        return True


def main():
    pygame.init()
    screen = pygame.display.set_mode((W, H))
    pygame.display.set_caption('Chess Tutor - 커스텀 체스 강사')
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
