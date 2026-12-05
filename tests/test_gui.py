"""창 없이 화면 흐름 검사: 수 두기 → 강사 평가 → 봇 응수 → 질문, 그리고 스크린샷"""
import os
import sys
import tempfile
import time

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import pygame  # noqa: E402

from chess_tutor import gui, maker, pieces, tutor_ai  # noqa: E402
from chess_tutor.board import Board, parse_sq  # noqa: E402


def center(name):
    s = parse_sq(name)
    return (gui.BX + (s % 8) * gui.SQ + gui.SQ // 2, gui.BY + (7 - s // 8) * gui.SQ + gui.SQ // 2)


def wait(app, limit=60):
    t = time.time()
    while (app.busy or not app.results.empty()) and time.time() - t < limit:
        app.poll()
        time.sleep(0.05)
    app.poll()


def main(out='.'):
    tmp = os.path.join(tempfile.mkdtemp(), 'custom_pieces.json')   # 사용자의 custom_pieces.json은 건드리지 않음
    maker.PATH = pieces.CUSTOM_PATH = tmp
    pygame.init()
    screen = pygame.display.set_mode((gui.W, gui.H))
    app = gui.App(screen)
    app.settings['use_ai'] = False
    assert app.mode == 'make' and not any(getattr(a, '__name__', '') == 'close_maker' for _, a in (app.draw() or app.buttons))
    press(app, 'open_place')                    # 시작: 제작 화면 → (기물 없이) 배치 → 게임 시작 = 공식 체스
    press(app, 'start_custom_game')
    assert app.mode == 'play' and app.board.variant_name == '표준 체스'
    for a, b in [('e2', 'e4'), ('d1', 'h5')]:
        app.click(center(a))
        app.click(center(b))
        wait(app)
    app.click(center('f1'))                    # 선택 상태 보여 주기
    app.draw()
    pygame.image.save(screen, os.path.join(out, 'gui_play.png'))
    for q in ['왜?', '힌트', '나이트는 어떻게 움직여?', '기물 가치']:
        app.input = q
        app.send()
        wait(app)
    app.draw()
    pygame.image.save(screen, os.path.join(out, 'gui_chat.png'))
    for who, text, src in app.chat:
        print(f'[{who}|{src}] {text}')
    assert any(w == '봇' for w, _, _ in app.chat)
    special_rules(app)
    ai_after_basic(app)
    opening_question(app, screen, out)
    piece_maker(app, screen, out)
    placement(app, screen, out)
    print('ok')


def play(app, a, b):
    app.click(center(a))
    app.click(center(b))
    wait(app)


def special_rules(app):
    # 캐슬링: 킹을 두 칸 옮기면 룩도 따라옴
    app.board = Board.from_fen('r3k2r/pppppppp/8/8/8/8/PPPPPPPP/R3K2R w KQkq - 0 1', app.types)
    play(app, 'e1', 'g1')
    assert app.board.sq[parse_sq('f1')].kind == 'R' and app.board.sq[parse_sq('g1')].kind == 'K'
    assert any(w == '나' and '캐슬링' in t for w, t, _ in app.chat[-4:])
    for who, text, src in app.chat[-4:]:
        print(f'[{who}|{src}] {text}')
    # 내 수로 게임이 끝나면 (봇이 안 둠) 무르기는 한 수만
    app.board = Board.from_fen('6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1', app.types)
    play(app, 'a1', 'a8')
    assert app.board.outcome() == ('checkmate', 'w') and '체크메이트' in app.chat[-1][1]
    app.undo()
    assert app.board.turn == 'w' and not app.board.history
    # 무승부 안내
    app.board = Board.from_fen('4k3/8/8/8/8/8/8/4K3 w - - 0 1', app.types)
    app.announce_outcome()
    assert '기물이 부족' in app.chat[-1][1]
    print('special rules in GUI: ok')



def ai_after_basic(app):
    """AI가 켜져 있으면: 기본 문장이 먼저 나오고 봇이 바로 두며, 몇 초 뒤 그 자리가 AI 문장으로 바뀜 (가짜 AI 서버, 6초)"""
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Fake(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, obj):
            data = json.dumps(obj).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self.reply({'models': [{'name': app.settings['ai_model']}]})

        def do_POST(self):
            self.rfile.read(int(self.headers['Content-Length']))
            time.sleep(6.0)                     # 봇이 두는 것(약 1~2초)보다 확실히 늦게
            self.reply({'message': {'content': '전개하는 좋은 수예요.'}, 'done_reason': 'stop'})

    srv = HTTPServer(('127.0.0.1', 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    saved = tutor_ai.OLLAMA, app.settings['use_ai']
    tutor_ai.OLLAMA, app.settings['use_ai'] = f'http://127.0.0.1:{srv.server_port}', True
    app.new_game()
    assert app.coach.tutor.status.startswith('AI:'), app.coach.tutor.status
    play(app, 'g1', 'f3')                       # 봇까지 둘 때까지 기다림 (AI 문장은 아직)
    assert any(src == gui.PENDING for _, _, src in app.chat) and app.board.turn == 'w'
    t = time.time()
    while any(src == gui.PENDING for _, _, src in app.chat) and time.time() - t < 20:
        app.poll()
        time.sleep(0.05)
    assert any(src == 'ai' and text == '전개하는 좋은 수예요.' for _, text, src in app.chat), app.chat[-3:]
    srv.shutdown()
    tutor_ai.OLLAMA, app.settings['use_ai'] = saved
    app.new_game()
    print('AI after basic text: ok')


def opening_question(app, screen, out):
    """F3 '무슨 오프닝이야?' → 이름·아이디어·출처"""
    app.new_game()
    app.board = gui.Board('standard', app.types)
    for a, b in [('e2', 'e4'), ('g1', 'f3')]:
        play(app, a, b)
    app.input = '무슨 오프닝이야?'
    app.send()
    wait(app)
    answer = app.chat[-1][1]
    assert '오프닝' in answer and '출처' in answer or '대표 수순' in answer, answer
    app.draw()
    pygame.image.save(screen, os.path.join(out, 'gui_opening.png'))
    print('opening question: ok |', answer.split(chr(10))[0])


def press(app, label):
    app.draw()
    rect = next(r for r, a in app.buttons if getattr(a, '__name__', '') == label)
    app.click(rect.center)


def piece_maker(app, screen, out):
    """커스텀 버튼 → 칸 클릭으로 기물 만들기 → 저장 → 게임에 반영"""
    app.board = gui.Board('standard', app.types)
    press(app, 'open_maker')
    assert app.mode == 'make' and app.editing[1] == 'C1'
    app.click(center('d6'))                    # d4 기준 (0, 2): 뛰기
    app.click(center('e4'))                    # (1, 0): 뛰기 → 한 번 더 → 미끄러지기
    app.click(center('e4'))
    app.click(center('c5'))                    # (-1, 1): 뛰기 → 두 번 더 → 취소
    app.click(center('c5'))
    app.click(center('c5'))
    assert app.draft.leaps == [(0, 2)] and app.draft.slides == [(1, 0)], (app.draft.leaps, app.draft.slides)
    assert app.value is not None
    app.draw()
    pygame.image.save(screen, os.path.join(out, 'gui_maker.png'))
    press(app, 'save_piece')
    press(app, 'new_draft')
    assert app.editing[1] == 'C2'
    app.click(center('f5'))                    # C2: (2, 1) 뛰기만, 저장 안 함
    press(app, 'close_maker')                  # 저장 안 한 변경 → 한 번은 경고
    assert app.mode == 'make' and '저장하지 않은' in app.maker_msg
    press(app, 'close_maker')
    assert app.mode == 'play'
    names = {t.name for t in app.types.values()}
    assert 'C1' in names and 'C2' not in names, names
    assert app.board.variant_name == '표준 체스'           # 시작은 항상 공식 체스
    print('piece maker: ok')


def placement(app, screen, out):
    """기물 만들기 → 다음: 배치하기 → 칸 고르고 기물 놓기 → 게임 시작 → F5도 내 배치"""
    press(app, 'open_maker')
    press(app, 'open_place')
    assert app.mode == 'place'
    c1 = next(k for k, t in app.place_types.items() if t.name == 'C1')
    app.click(center('b1'))
    app.put(c1)                                 # 백 나이트 자리에 C1
    app.click(center('g8'))
    app.put(c1)                                 # 흑 나이트 자리에 C1
    app.click(center('e4'))
    assert app.place_sel is None and '1~2줄' in app.place_msg      # 가운데는 못 놓음
    app.click(center('e1'))
    app.put(None)                               # 백 킹을 치우면 시작 못 함
    press(app, 'start_custom_game')
    assert app.mode == 'place' and '백 킹' in app.place_msg
    app.click(center('d1'))
    app.put('K')                                # 퀸 자리에 킹 → 다시 하나
    app.click(center('b1'))
    app.draw()
    pygame.image.save(screen, os.path.join(out, 'gui_place.png'))
    press(app, 'start_custom_game')
    assert app.mode == 'play' and app.board.variant_name == '내 배치'
    sq = app.board.sq
    assert sq[parse_sq('b1')].kind == c1 and sq[parse_sq('b1')].color == 'w'
    assert sq[parse_sq('g8')].kind == c1 and sq[parse_sq('g8')].color == 'b'
    assert sq[parse_sq('d1')].kind == 'K' and sq[parse_sq('e1')] is None
    app.draw()
    pygame.image.save(screen, os.path.join(out, 'gui_custom_game.png'))
    play(app, 'b1', 'b3')                       # C1: 앞으로 2칸 뛰기 → 봇이 응수
    assert app.board.sq[parse_sq('b3')].kind == c1 and app.board.turn == 'w'
    app.new_game()                              # F5: 내 배치 유지
    assert app.board.variant_name == '내 배치'
    app.draw()
    assert not any(getattr(a, '__name__', '') == 'standard_game' for _, a in app.buttons)   # 공식 체스 토글 없음
    print('placement: ok')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else '.')
