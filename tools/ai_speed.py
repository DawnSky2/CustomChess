"""
ai_speed.py — AI 문장 생성 시간과 결과 확인 (Ollama 실행 필요)

사용: python tools/ai_speed.py [모델 이름]   (기본: settings의 ai_model)
첫 번째 측정은 모델 로딩 시간을 포함한다.
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from chess_tutor.board import Board  # noqa: E402
from chess_tutor.engine import Engine  # noqa: E402
from chess_tutor.explain import Explainer, template  # noqa: E402
from chess_tutor.opening import find_move  # noqa: E402
from chess_tutor.settings import load_settings  # noqa: E402
import chess_tutor.tutor_ai as tutor_ai  # noqa: E402
from chess_tutor.tutor_ai import ask_ollama, ollama_models, verify  # noqa: E402

tutor_ai.TIMEOUT = 300          # 측정용 제한 시간

model = sys.argv[1] if len(sys.argv) > 1 else load_settings()['ai_model']
print('모델:', model)
models = ollama_models()
print('설치된 모델:', models)
if models is None:
    sys.exit('Ollama가 꺼져 있어요. Ollama를 실행한 뒤 다시 해 주세요.')

b = Board('standard')
for u in 'e2e4 e7e5 g1f3 b8c6'.split():
    b.push(find_move(b, u))
explainer = Explainer(Engine(b.types, depth=2))
cases = [(find_move(b, 'f1c4'), '방금 내가 둔 수가 어땠는지 설명해 줘.'),
         (find_move(b, 'a2a4'), '방금 내가 둔 수가 어땠는지 설명해 줘.')]
names = [t.name for t in b.types.values()]
for i, (move, question) in enumerate(cases + cases[:1]):
    facts = explainer.explain(b, move)
    t = time.time()
    try:
        text = ask_ollama(model, template(facts), question)
    except Exception as e:
        print(f'\n--- {i + 1}번째: 오류 {e.__class__.__name__}: {e}  ({time.time() - t:.1f}초 뒤)')
        if hasattr(e, 'read'):
            print('Ollama 응답:', e.read().decode('utf-8', 'replace'))
        continue
    dt = time.time() - t
    problems = verify(text, facts, names, template(facts))
    print(f'\n--- {i + 1}번째 ({dt:.1f}초){" (모델 불러오기 포함)" if i == 0 else ""}')
    print('[기본 문장]\n' + template(facts))
    print('[AI 문장]\n' + text)
    print('[검사]', '통과' if not problems else '실패: ' + ', '.join(problems))
    st = tutor_ai.LAST_STATS
    if st:
        sec = lambda k: st.get(k, 0) / 1e9                                   # noqa: E731
        print(f'[시간 내역] 모델 불러오기 {sec("load_duration"):.1f}초 · '
              f'읽기 {st.get("prompt_eval_count", 0)}토큰 {sec("prompt_eval_duration"):.1f}초 · '
              f'쓰기 {st.get("eval_count", 0)}토큰 {sec("eval_duration"):.1f}초'
              + (f' ({st["eval_count"] / sec("eval_duration"):.1f}토큰/초)' if sec('eval_duration') else '')
              + f' · 끝난 이유 {st.get("done_reason")}')
