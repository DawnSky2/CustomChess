"""창 없이 화면 흐름 검사: 수 두기 → 강사 평가 → 봇 응수 → 질문, 그리고 스크린샷"""
import os
import sys
import tempfile
import time

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import pygame  # noqa: E402

from chess_tutor import gui, maker, pieces  # noqa: E402
from chess_tutor.board import Board, parse_sq  # noqa: E402


def center(name, flip=False):
    s = parse_sq(name)
    return gui.square_rect(s % 8, s // 8, flip).center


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
    for who, text in app.chat:
        print(f'[{who}] {text}')
    assert any(w == '봇' for w, _ in app.chat)
    answers = [t for w, t in app.chat if w == '강사']
    assert not any(t.startswith('이렇게 물어보세요') for t in answers[2:]), '"왜?"에 도움말 대신 평가가 나와야 함'
    special_rules(app)
    opening_question(app, screen, out)
    piece_maker(app, screen, out)
    placement(app, screen, out)
    pvp(app, screen, out)
    play_black(app, screen, out)
    print('ok')


def play(app, a, b):
    app.click(center(a, app.flipped()))
    app.click(center(b, app.flipped()))
    wait(app)


def special_rules(app):
    # 캐슬링: 킹을 두 칸 옮기면 룩도 따라옴
    app.board = Board.from_fen('r3k2r/pppppppp/8/8/8/8/PPPPPPPP/R3K2R w KQkq - 0 1', app.types)
    play(app, 'e1', 'g1')
    assert app.board.sq[parse_sq('f1')].kind == 'R' and app.board.sq[parse_sq('g1')].kind == 'K'
    assert any(w == '나' and t == 'O-O' for w, t in app.chat[-4:])
    for who, text in app.chat[-4:]:
        print(f'[{who}] {text}')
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
    """새 게임 버튼 → 칸 클릭으로 기물 만들기 → 저장 → 게임에 반영"""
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
    """기물 만들기 → 다음: 배치하기 → 칸 고르고 기물 놓기 → 게임 시작 → 새 판도 내 배치"""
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
    app.new_game()                              # 새 판: 내 배치 유지
    assert app.board.variant_name == '내 배치'
    app.draw()
    assert not any(getattr(a, '__name__', '') == 'standard_game' for _, a in app.buttons)   # 공식 체스 토글 없음
    print('placement: ok')


def pvp(app, screen, out):
    """2인 대전: 봇 없이 번갈아 두기, 흑도 강사 평가, 잡은 점수, 무르기는 한 수씩"""
    press(app, 'open_maker')
    press(app, 'open_place')
    app.reset_layout()
    press(app, 'start_pvp_game')
    assert app.mode == 'play' and app.pvp and app.board.variant_name == '표준 체스'
    play(app, 'e2', 'e4')
    assert app.board.turn == 'b' and not any(w == '봇' for w, _ in app.chat)
    play(app, 'd7', 'd5')
    assert app.board.turn == 'w' and any(w == '흑' for w, _ in app.chat)
    assert app.chat[-1][0] == '강사' and app.chat[-1][1].startswith('흑 ')
    play(app, 'e4', 'd5')
    play(app, 'd8', 'd5')
    pawn = app.coach.engine.values['P']
    assert app.captured_points() == {'w': pawn, 'b': pawn}
    app.draw()
    pygame.image.save(screen, os.path.join(out, 'gui_pvp.png'))
    press(app, 'undo')                          # [무르기] 버튼
    assert app.board.turn == 'b' and len(app.board.history) == 3 and '흑의 수' in app.chat[-1][1]
    assert app.captured_points() == {'w': pawn, 'b': 0.0}
    app.board = Board.from_fen('6k1/8/8/8/8/8/r4PPP/6K1 b - - 0 1', app.types)
    play(app, 'a2', 'a1')
    assert '흑의 승리' in app.chat[-1][1] or any('흑의 승리' in t for _, t in app.chat[-3:])
    app.new_game()
    assert app.pvp
    press(app, 'open_maker')                    # [새 게임] → 기물 제작 화면
    assert app.mode == 'make'
    press(app, 'close_maker')
    assert app.mode == 'play' and not any(a.__name__ == 'undo' for _, a in app.buttons)   # 둔 수가 없으면 무르기 꺼짐
    print('pvp: ok')
    toggles(app, screen, out)


def toggles(app, screen, out):
    """패널의 자동 평가 스위치"""
    app.draw()
    press(app, 'toggle_explain')
    assert not app.settings['auto_explain']
    n = len(app.chat)
    play(app, 'e2', 'e4')
    assert len(app.chat) == n + 1 and app.chat[-1][0] == '백'      # 평가 없이 수만
    press(app, 'toggle_explain')
    assert app.settings['auto_explain']
    app.draw()
    pygame.image.save(screen, os.path.join(out, 'gui_toggles.png'))
    print('toggles: ok')


def play_black(app, screen, out):
    """흑으로 봇전: 봇(백)이 먼저 두고, 판이 뒤집히고, 무르기는 내 수 + 봇 수"""
    press(app, 'open_maker')
    press(app, 'open_place')
    app.reset_layout()
    press(app, 'start_black_game')
    wait(app)
    assert app.player == 'b' and app.flipped() and len(app.board.history) == 1 and app.board.turn == 'b'
    assert gui.square_at(center('e8', True), True) == (4, 7) and center('e8', True)[1] > center('e1', True)[1]
    app.undo()
    assert len(app.board.history) == 1                    # 봇의 첫 수만 있으면 무르지 않음
    app.click(center('d7', True))
    app.click(center('d5', True))
    wait(app)
    assert app.board.turn == 'b' and len(app.board.history) == 3 and any(w == '봇' for w, _ in app.chat)
    app.draw()
    pygame.image.save(screen, os.path.join(out, 'gui_black.png'))
    app.undo()
    assert app.board.turn == 'b' and len(app.board.history) == 1
    print('play black: ok')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else '.')
