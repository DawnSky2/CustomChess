"""
tutor_ai.py — 엔진이 만든 기본 설명을 오픈소스 AI(Ollama)로 자연스러운 문장으로 바꾼다.

1. 기본 설명(explain.template)과 질문을 AI에 보낸다.
2. AI 문장에 facts에 없는 칸·이름·숫자·용어나 한국어가 아닌 글자가 있으면 버린다 (verify).
3. 버리거나 AI를 못 쓰면 기본 설명을 그대로 쓴다.
기본 모델: qwen3:4b-instruct (Apache 2.0) — 설치: ollama pull qwen3:4b-instruct
"""
import json
import re
import urllib.request

OLLAMA = 'http://127.0.0.1:11434'
DEFAULT_MODEL = 'qwen3:4b-instruct'
TIMEOUT = 60

SYSTEM = (
    '너는 친절한 체스 강사야. 아래 "기본 설명"은 체스 엔진이 계산한 정확한 내용이야. '
    '이것을 바탕으로 질문에 답하되, 초보자가 이해하기 쉬운 자연스러운 한국어 2~4문장으로 말해.\n'
    '규칙:\n'
    '1. 기본 설명에 있는 내용만 써. 없는 기물, 칸, 숫자, 수순, 이유, 오프닝 이름을 지어내지 마.\n'
    '2. 칸 이름(예: e4)과 숫자는 기본 설명에 적힌 그대로 써.\n'
    '3. 존댓말, 목록이나 제목 없이 문장만.\n'
    '4. 질문이 기본 설명으로 답할 수 없는 내용이면 "그 부분은 계산 결과에 없어서 확실히 말할 수 없어요."라고 답해.\n'
    '/no_think'
)
MAX_TOKENS = 200        # 답 길이 제한
LAST_STATS = {}         # 마지막 호출의 시간 기록 (tools/ai_speed.py)

SQUARE = re.compile(r'(?<![A-Za-z])[a-h][1-8](?![0-9])')   # 칸 이름 (e4)
NUMBER = re.compile(r'\d+(?:\.\d+)?')
# 용어 → 그 용어를 쓰려면 facts에 있어야 하는 사실 종류
CONCEPTS = [('체크메이트|외통', ('checkmate', 'mate_in', 'allows_mate')),
            ('체크(?!메이트)', ('check', 'checkmate')),
            ('포크|양수겸장', ('fork',)),
            ('승진|프로모션', ('promotion',)),
            ('캐슬링', ('castles',)),
            ('앙파상', ('en_passant',))]
FOREIGN = re.compile(r'[一-鿿぀-ヿ]')      # 한자·일본어 가나
HANGUL = re.compile(r'[가-힣]')
LATIN = re.compile(r'[A-Za-z]')


def ollama_models():
    """설치된 모델 이름 목록 (Ollama가 꺼져 있으면 None)"""
    try:
        with urllib.request.urlopen(OLLAMA + '/api/tags', timeout=2) as r:
            return [m['name'] for m in json.load(r).get('models', [])]
    except Exception:
        return None


def ask_ollama(model, context, question):
    """기본 설명(context)과 질문 → AI 문장"""
    body = {
        'model': model, 'stream': False, 'think': False, 'keep_alive': '30m',    # 모델을 30분간 메모리에 유지
        'options': {'temperature': 0.3, 'num_predict': MAX_TOKENS},
        'messages': [{'role': 'system', 'content': SYSTEM},
                     {'role': 'user', 'content': f'기본 설명:\n{context}\n\n질문: {question}'}],
    }
    req = urllib.request.Request(OLLAMA + '/api/chat', data=json.dumps(body).encode('utf-8'),
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        res = json.load(r)
    LAST_STATS.clear()
    LAST_STATS.update({k: res[k] for k in ('load_duration', 'prompt_eval_count', 'prompt_eval_duration',
                                             'eval_count', 'eval_duration', 'done_reason') if k in res})
    text = re.sub(r'<think>.*?</think>', '', res['message']['content'], flags=re.S).strip()
    if res.get('done_reason') == 'length':                # 잘린 답은 마지막 완성 문장까지만
        end = max(text.rfind('.'), text.rfind('요'))
        text = text[:end + 1] if end > 0 else text
    return text


def verify(text, facts, names, context=''):
    """AI 문장에서 facts/context에 없는 내용 찾기 → 문제 목록 (비면 통과)"""
    src = json.dumps(facts, ensure_ascii=False) + context
    problems = []
    for sq in set(SQUARE.findall(text)):
        if sq not in src:
            problems.append(f'칸 {sq}')
    for name in names:                                    # 기물·오프닝 이름
        if name in text and name not in src:
            problems.append(f'이름 {name}')
    numbers_in_facts = {float(n) for n in NUMBER.findall(src)}
    for n in NUMBER.findall(SQUARE.sub('', text)):
        if float(n) not in numbers_in_facts and float(n) not in (1.0, 2.0):    # '한두 수' 표현 허용
            problems.append(f'숫자 {n}')
    for word, needs in CONCEPTS:
        if re.search(word, text) and not any(f'"{n}"' in src for n in needs):
            problems.append(f'용어 {word.split("|")[0].split("(")[0]}')
    if FOREIGN.search(text) or len(LATIN.findall(SQUARE.sub('', text))) > len(HANGUL.findall(text)):
        problems.append('한국어가 아닌 글자')                # 한자/가나, 또는 영어가 한글보다 많음
    if not text.strip():
        problems.append('빈 답')
    return problems


class Tutor:
    """질문 + facts → (답, 출처: 'ai' / 'basic' / 'basic (검사 실패 이유)')"""

    def __init__(self, names, model=DEFAULT_MODEL, use_ai=True):
        self.names = sorted(set(names), key=len, reverse=True)    # 검사할 이름 목록 (긴 이름부터)
        self.model = model
        self.use_ai = use_ai
        self.status = self.check()

    def check(self):
        """AI 사용 가능 상태 문자열"""
        if not self.use_ai:
            return 'AI 꺼짐 (기본 문장)'
        models = ollama_models()
        if models is None:
            return 'Ollama가 실행 중이 아님 (기본 문장)'
        if not any(m == self.model or m.split(':')[0] == self.model for m in models):
            return f'모델 {self.model} 없음: ollama pull {self.model} (기본 문장)'
        return f'AI: {self.model}'

    def answer(self, facts, question, basic_text, fallback=None):
        """facts: 검사 기준, basic_text: AI에 줄 기본 설명(실패 시 표시), '출처:' 줄은 AI 문장 뒤에 붙인다"""
        fallback = fallback or basic_text
        if not self.status.startswith('AI:'):
            return fallback, 'basic'
        lines = basic_text.split('\n')
        context = '\n'.join(ln for ln in lines if not ln.startswith('출처:'))
        sources = [ln for ln in lines if ln.startswith('출처:')]
        try:
            text = ask_ollama(self.model, context, question)
        except Exception as e:
            return fallback, f'basic (AI 오류: {e.__class__.__name__})'
        problems = verify(text, facts, self.names, context)
        if problems:
            return fallback, 'basic (AI 문장 검사 실패: ' + ', '.join(problems[:3]) + ')'
        return '\n'.join([text] + sources), 'ai'
