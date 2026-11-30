"""창 없이 화면 흐름 검사: 수 두기 → 강사 평가 → 봇 응수 → 질문, 그리고 스크린샷"""
import os
import sys
import time

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import pygame  # noqa: E402

from chess_tutor import gui  # noqa: E402
from chess_tutor.board import parse_sq  # noqa: E402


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
    pygame.init()
    screen = pygame.display.set_mode((gui.W, gui.H))
    app = gui.App(screen)
    app.settings['use_ai'] = False
    for a, b in [('e2', 'e4'), ('d1', 'h5')]:
        app.click(center(a))
        app.click(center(b))
        wait(app)
    app.click(center('f1'))                    # 선택 상태 보여 주기
    app.draw()
    pygame.image.save(screen, os.path.join(out, 'gui_play.png'))
    for q in ['왜?', '힌트', '대주교는 어떻게 움직여?', '기물 가치']:
        app.input = q
        app.send()
        wait(app)
    app.draw()
    pygame.image.save(screen, os.path.join(out, 'gui_chat.png'))
    for who, text, src in app.chat:
        print(f'[{who}|{src}] {text}')
    assert any(w == '봇' for w, _, _ in app.chat)
    print('ok')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else '.')
