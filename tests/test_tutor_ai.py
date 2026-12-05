"""AI 문장 검사 테스트: 가짜 Ollama 서버로 (1) 정상 문장은 통과 (2) 지어낸 칸·기물·숫자는 거부되는지"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from chess_tutor import tutor_ai  # noqa: E402

REPLY = {'text': ''}


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, obj):
        data = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send({'models': [{'name': 'qwen3:4b-instruct'}]})

    def do_POST(self):
        self.rfile.read(int(self.headers['Content-Length']))
        self._send({'message': {'content': REPLY['text']}})


def main():
    srv = HTTPServer(('127.0.0.1', 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    tutor_ai.OLLAMA = f'http://127.0.0.1:{srv.server_port}'
    facts = {'side': '백', 'move': '퀸 d1→d4', 'verdict_text': '큰 실수', 'loss': 11.0,
             'reasons': [{'type': 'loses_material', 'piece': '퀸', 'square': 'd4', 'by': '폰', 'by_square': 'e5',
                          'plies': 1, 'net': -9.0}], 'best': '퀸 d1→h5'}
    t = tutor_ai.Tutor(['킹', '퀸', '룩', '비숍', '나이트', '폰', 'C1'])
    print('status:', t.status)
    cases = [
        ('<think>음</think>퀸을 d4로 옮기면 바로 다음 수에 e5의 폰이 퀸을 잡아요. 9점이나 손해라서 큰 실수예요. '
         '대신 퀸을 h5로 보내는 게 좋아요.', 'ai'),
        ('퀸을 d4로 옮기면 c6의 나이트가 퀸을 잡아요.', 'basic'),        # 없는 칸 c6, 없는 기물 나이트
        ('퀸을 d4로 옮기면 7점 손해예요.', 'basic'),                     # 없는 숫자 7
        ('皇后移动到d4是个错误。', 'basic'),                             # 한국어가 아님
        ('퀸을 d4로 옮기면 체크메이트를 당해요.', 'basic'),              # 사실에 없는 체크메이트
        ("Okay, let's see. The user is asking about the move d4. First, I need to check the basic explanation.",
         'basic'),                                                       # 영어로 '생각'을 늘어놓음
    ]
    for text, want in cases:
        REPLY['text'] = text
        ans, src = t.answer(facts, '왜 나쁜 수야?', '기본 문장')
        ok = src.startswith(want)
        print(f'{"OK " if ok else "FAIL"} [{src}] {ans[:60]}')
        assert ok
    srv.shutdown()
    print('ok')


if __name__ == '__main__':
    main()
