"""
tutor_ai.py — 강사 봇의 말투: 엔진이 정한 사실(facts)을 오픈소스 AI로 자연스러운 문장으로 바꾼다.

구조 (틀린 설명을 막는 장치)
    1. 사실은 엔진이 정한다     : explain.py가 계산한 수순에서 facts를 만든다 (기물·칸·점수·수순)
    2. AI는 문장만 만든다       : facts(JSON)와 질문을 주고 "facts에 있는 것만 써서" 설명하게 한다
    3. 검사                    : AI 문장에 facts에 없는 칸 이름(e4 등), 기물 이름, 숫자, 용어(체크·체크메이트·
                                 포크·승진·캐슬링·앙파상)가 있거나 한국어가 아닌 글자(한자 등)가 섞이면 그 문장을 버린다
                                 (한계: 문장의 논리까지는 검사하지 못한다. 예를 들어 사실 속 두 기물의 관계를 뒤바꿔 말하면
                                  이름·칸은 맞아서 통과할 수 있다)
    4. 대체                    : 버리거나 AI를 못 쓰면 explain.template()의 기본 문장을 보여 준다
    → 화면에는 어느 쪽 문장인지 표시한다 (AI / 기본)

AI 실행: Ollama (https://ollama.com, 내 컴퓨터에서 오픈소스 언어 모델을 돌리는 프로그램)
    기본 모델: qwen3:4b (Alibaba Qwen3, Apache 2.0, 한국어 포함 119개 언어, 약 2.5GB)
        설치: Ollama 설치 후  ollama pull qwen3:4b
        느리면 settings.json의 ai_model을 qwen3:1.7b로 (더 빠르지만 문장이 어색할 수 있음)
    Qwen3는 답하기 전에 '생각'을 길게 쓰는 모드가 있어서 끈다 (think=false, /no_think)
"""
import json
import re
import urllib.request

OLLAMA = 'http://127.0.0.1:11434'
DEFAULT_MODEL = 'qwen3:4b'
TIMEOUT = 60

SYSTEM = (
    '너는 친절한 체스 강사야. 사용자가 둔 수가 왜 좋은지 또는 왜 나쁜지 한국어로 설명해.\n'
    '규칙:\n'
    '1. 아래 FACTS(JSON)에 있는 내용만 사용해. FACTS에 없는 기물, 칸, 숫자, 수순, 전략 이유를 지어내지 마.\n'
    '2. 칸 이름은 FACTS에 적힌 그대로(예: e4) 써.\n'
    '3. 2~4문장, 존댓말, 초보자도 이해하게. 목록이나 제목 없이 문장만.\n'
    '4. 질문이 FACTS로 답할 수 없는 내용이면 "그 부분은 계산 결과에 없어서 확실히 말할 수 없어요."라고 답해.\n'
    '/no_think'
)

SQUARE = re.compile(r'(?<![A-Za-z])[a-h][1-8](?![0-9])')   # 한글 조사가 바로 붙어도 찾게 (c6의)
NUMBER = re.compile(r'\d+(?:\.\d+)?')
# 문장에 이 용어가 나오면 facts에 해당하는 사실(type)이 있어야 함
CONCEPTS = [('체크메이트|외통', ('checkmate', 'mate_in', 'allows_mate')),
            ('체크(?!메이트)', ('check', 'checkmate')),
            ('포크|양수겸장', ('fork',)),
            ('승진|프로모션', ('promotion',)),
            ('캐슬링', ('castles',)),
            ('앙파상', ('en_passant',))]
FOREIGN = re.compile(r'[一-鿿぀-ヿ]')      # 한자·일본어 가나


def ollama_models():
    """설치된 모델 이름 목록 (Ollama가 꺼져 있으면 None)"""
    try:
        with urllib.request.urlopen(OLLAMA + '/api/tags', timeout=2) as r:
            return [m['name'] for m in json.load(r).get('models', [])]
    except Exception:
        return None


def ask_ollama(model, facts, question):
    body = {
        'model': model, 'stream': False, 'think': False,
        'options': {'temperature': 0.3},
        'messages': [{'role': 'system', 'content': SYSTEM},
                     {'role': 'user', 'content': 'FACTS:\n' + json.dumps(facts, ensure_ascii=False)
                      + f'\n\n질문: {question}'}],
    }
    req = urllib.request.Request(OLLAMA + '/api/chat', data=json.dumps(body).encode('utf-8'),
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        text = json.load(r)['message']['content']
    return re.sub(r'<think>.*?</think>', '', text, flags=re.S).strip()


def verify(text, facts, piece_names):
    """AI 문장이 facts에 없는 것을 말하는지 검사 → 문제 목록 (비어 있으면 통과)"""
    src = json.dumps(facts, ensure_ascii=False)
    problems = []
    for sq in set(SQUARE.findall(text)):
        if sq not in src:
            problems.append(f'칸 {sq}')
    for name in piece_names:
        if name in text and name not in src:
            problems.append(f'기물 {name}')
    numbers_in_facts = {float(n) for n in NUMBER.findall(src)}
    for n in NUMBER.findall(SQUARE.sub('', text)):
        if float(n) not in numbers_in_facts and float(n) not in (1.0, 2.0):    # '한두 수' 같은 표현은 허용
            problems.append(f'숫자 {n}')
    for word, needs in CONCEPTS:
        if re.search(word, text) and not any(f'"{n}"' in src for n in needs):
            problems.append(f'용어 {word.split("|")[0].split("(")[0]}')
    if FOREIGN.search(text):
        problems.append('한국어가 아닌 글자')
    if not text.strip():
        problems.append('빈 답')
    return problems


class Tutor:
    """질문 + facts → (답, 출처)   출처: 'ai' / 'basic' / 'basic (AI 문장 검사 실패: ...)'"""

    def __init__(self, piece_names, model=DEFAULT_MODEL, use_ai=True):
        self.piece_names = sorted(set(piece_names), key=len, reverse=True)
        self.model = model
        self.use_ai = use_ai
        self.status = self.check()

    def check(self):
        if not self.use_ai:
            return 'AI 꺼짐 (기본 문장)'
        models = ollama_models()
        if models is None:
            return 'Ollama가 실행 중이 아님 (기본 문장)'
        if not any(m == self.model or m.split(':')[0] == self.model for m in models):
            return f'모델 {self.model} 없음: ollama pull {self.model} (기본 문장)'
        return f'AI: {self.model}'

    def answer(self, facts, question, basic_text):
        if not self.status.startswith('AI:'):
            return basic_text, 'basic'
        try:
            text = ask_ollama(self.model, facts, question)
        except Exception as e:
            return basic_text, f'basic (AI 오류: {e.__class__.__name__})'
        problems = verify(text, facts, self.piece_names)
        if problems:
            return basic_text, 'basic (AI 문장 검사 실패: ' + ', '.join(problems[:3]) + ')'
        return text, 'ai'
