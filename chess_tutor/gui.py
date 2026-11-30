"""
gui.py — 게임 화면: 왼쪽 체스판(나 = 백, 봇 = 흑), 오른쪽 강사 채팅

조작
    마우스: 내 기물 클릭 → 갈 수 있는 칸 표시 → 칸 클릭으로 두기 (승진은 첫 번째 후보, 보통 퀸)
    채팅: 아래 입력칸에 질문을 쓰고 Enter (한글 입력 가능)
    F1 힌트 · F2 위협 · Ctrl+Z 무르기(내 수와 봇 수) · F5 새 게임 · Tab 변형 바꾸기 · ESC 끝내기

무거운 계산(강사 평가, 봇의 수)은 뒤에서 따로 돌려서 화면이 멈추지 않게 한다 (threading + queue).
"""
import queue
import threading

import pygame

from chess_tutor.board import Board
from chess_tutor.coach import Coach, HELP
from chess_tutor.pieces import list_variants, load_pieces
from chess_tutor.settings import load_settings, save_settings

W, H = 1200, 760
SQ = 84
BX, BY = 32, 44
PANEL_X = BX + SQ * 8 + 28
LIGHT, DARK = (238, 222, 190), (181, 136, 99)
BG, TEXT, SUB = (24, 26, 34), (235, 235, 240), (150, 155, 170)
HIL, MOVE_DOT, LAST = (246, 214, 92), (40, 40, 40), (205, 210, 120)
GLYPH = {'K': '♚', 'Q': '♛', 'R': '♜', 'B': '♝', 'N': '♞', 'P': '♟'}
SOURCE_COLOR = {'ai': (120, 200, 255), 'basic': (190, 190, 200)}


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
        self.f_piece = font(30)
        self.f_glyph = pygame.font.SysFont('segoeuisymbol,dejavusans,notosanssymbols2', 62)
        self.types = load_pieces()
        self.jobs = queue.Queue()
        self.results = queue.Queue()
        threading.Thread(target=self.worker, daemon=True).start()
        self.new_game()

    # -- 게임 -------------------------------------------------------------------
    def new_game(self, variant=None):
        if variant:
            self.settings['variant'] = variant
            save_settings(self.settings)
        self.board = Board(self.settings['variant'], self.types)
        self.coach = Coach(self.types, self.settings)
        self.selected = None
        self.targets = []
        self.busy = False
        self.chat = []
        self.input = ''
        self.composing = ''
        self.scroll = 0
        self.say(f'새 게임: {self.board.variant_name}. 당신은 백이에요. 강사 상태: {self.coach.tutor.status}', 'basic')
        self.say(HELP, 'basic')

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
                        self.results.put(('say', self.coach.on_player_move(before, move)))
                    after = before.copy()
                    after.push(move)
                    if after.outcome() is None:
                        self.results.put(('bot', self.coach.bot_move(after)))
                elif kind == 'ask':
                    self.results.put(('say', self.coach.ask(*args)))
            except Exception as e:                       # 계산 오류가 나도 화면은 계속
                self.results.put(('say', (f'계산 중 오류: {e.__class__.__name__}: {e}', 'basic')))
            self.results.put(('done', None))

    def submit(self, kind, args):
        self.busy = True
        self.jobs.put((kind, args))

    def poll(self):
        while not self.results.empty():
            kind, val = self.results.get()
            if kind == 'say':
                text, source = val
                self.say(text, source)
            elif kind == 'bot' and val is not None:
                text = self.board.move_text(val)
                self.board.push(val)
                self.say(text, 'basic', who='봇')
                self.announce_outcome()
            elif kind == 'done':
                self.busy = self.jobs.qsize() > 0

    def announce_outcome(self):
        res = self.board.outcome()
        if res:
            kind, winner = res
            text = {'checkmate': '체크메이트', 'stalemate': '스테일메이트 (무승부)', 'royal_lost': '킹이 잡힘'}[kind]
            who = '' if winner is None else (' — 당신의 승리!' if winner == 'w' else ' — 봇의 승리')
            self.say(f'게임 끝: {text}{who}  (F5: 새 게임)', 'basic')

    def click(self, pos):
        if self.busy or self.board.turn != 'w' or self.board.outcome():
            return
        x, y = (pos[0] - BX) // SQ, 7 - (pos[1] - BY) // SQ
        if not (0 <= x < 8 and 0 <= y < 8):
            return
        s = y * 8 + x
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
        if self.busy or len(self.board.history) < 2:
            return
        self.board.pop()
        self.board.pop()
        self.coach.last_facts = None
        self.selected, self.targets = None, []
        self.say('두 수를 물렀어요 (내 수 + 봇 수).', 'basic')

    def send(self):
        q = self.input.strip()
        self.input = ''
        if not q or self.busy:
            return
        self.say(q, 'basic', who='나')
        self.submit('ask', (q, self.board.copy()))

    # -- 그리기 -----------------------------------------------------------------
    def draw_board(self):
        s = self.screen
        last = self.board.history[-1][0] if self.board.history else None
        for y in range(8):
            for x in range(8):
                sqi = y * 8 + x
                r = pygame.Rect(BX + x * SQ, BY + (7 - y) * SQ, SQ, SQ)
                c = LIGHT if (x + y) % 2 else DARK
                if last and sqi in (last.frm, last.to):
                    c = tuple((a + b) // 2 for a, b in zip(c, LAST))
                if sqi == self.selected:
                    c = HIL
                pygame.draw.rect(s, c, r)
                p = self.board.sq[sqi]
                if p:
                    self.draw_piece(p, r)
                if x == 0:
                    s.blit(self.f_small.render(str(y + 1), True, SUB), (BX - 18, r.y + 4))
            s.blit(self.f_small.render('abcdefgh'[y], True, SUB), (BX + y * SQ + SQ // 2 - 4, BY + 8 * SQ + 4))
        for m in self.targets:
            r = pygame.Rect(BX + (m.to % 8) * SQ, BY + (7 - m.to // 8) * SQ, SQ, SQ)
            if self.board.sq[m.to]:
                pygame.draw.rect(s, (200, 60, 60), r, 4)
            else:
                pygame.draw.circle(s, MOVE_DOT, r.center, 10)

    def draw_piece(self, p, r):
        s = self.screen
        white = p.color == 'w'
        fill, edge = ((250, 250, 250), (30, 30, 30)) if white else ((30, 30, 30), (240, 240, 240))
        if p.kind in GLYPH and self.f_glyph.size(GLYPH[p.kind])[0] > 10:
            g = self.f_glyph.render(GLYPH[p.kind], True, fill)
            o = self.f_glyph.render(GLYPH[p.kind], True, edge)
            for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
                s.blit(o, o.get_rect(center=(r.centerx + dx, r.centery + dy)))
            s.blit(g, g.get_rect(center=r.center))
        else:                                             # 커스텀 기물: 원 + 이름 첫 글자
            pygame.draw.circle(s, fill, r.center, SQ // 2 - 8)
            pygame.draw.circle(s, edge, r.center, SQ // 2 - 8, 3)
            t = self.f_piece.render(self.types[p.kind].name[0], True, edge)
            s.blit(t, t.get_rect(center=r.center))

    def draw_panel(self):
        s = self.screen
        x0, w = PANEL_X, W - PANEL_X - 20
        s.blit(self.f_title.render(f'강사 · {self.board.variant_name}', True, TEXT), (x0, 12))
        st = self.coach.tutor.status
        s.blit(self.f_small.render(st, True, SOURCE_COLOR['ai'] if st.startswith('AI') else SUB), (x0, 42))
        # 채팅 (아래에서 위로)
        top, bottom = 70, H - 110
        y = bottom
        lines = []
        for who, text, source in self.chat:
            color = TEXT if who == '나' else (SOURCE_COLOR['ai'] if source == 'ai' else (230, 230, 210) if who == '봇' else SOURCE_COLOR['basic'])
            block = [(f'[{who}]', SUB)] + [(ln, color) for ln in wrap(text, self.f, w)]
            if who == '강사' and source != 'basic':
                block.append((('AI 문장' if source == 'ai' else source), SUB))
            lines += block + [('', TEXT)]
        lines = lines[:len(lines) - self.scroll] if self.scroll else lines
        for text, color in reversed(lines):
            y -= 24
            if y < top:
                break
            s.blit(self.f.render(text, True, color), (x0, y))
        # 입력칸
        box = pygame.Rect(x0, H - 96, w, 40)
        pygame.draw.rect(s, (40, 44, 58), box, border_radius=6)
        shown = self.input + self.composing
        t = self.f.render(shown or '질문을 입력하고 Enter (예: 왜?  힌트  위협?)', True, TEXT if shown else SUB)
        s.blit(t, (box.x + 10, box.y + 9))
        pygame.key.set_text_input_rect(box)
        state = '계산 중...' if self.busy else ('당신 차례 (백)' if self.board.turn == 'w' else '봇 차례')
        if self.board.in_check() and not self.board.outcome():
            state += ' · 체크!'
        s.blit(self.f_small.render(state + '   F1 힌트 · F2 위협 · Ctrl+Z 무르기 · F5 새 게임 · Tab 변형', True, SUB),
               (x0, H - 44))

    def draw(self):
        self.screen.fill(BG)
        self.draw_board()
        self.draw_panel()
        pygame.display.flip()

    # -- 입력 -------------------------------------------------------------------
    def handle(self, e):
        if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            self.click(e.pos)
        elif e.type == pygame.MOUSEWHEEL:
            self.scroll = max(0, self.scroll + e.y * 2)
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
            elif e.key == pygame.K_F5 and not self.busy:
                self.new_game()
            elif e.key == pygame.K_TAB and not self.busy:
                names = list_variants()
                cur = self.settings['variant']
                self.new_game(names[(names.index(cur) + 1) % len(names)] if cur in names else names[0])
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
