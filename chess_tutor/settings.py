"""settings.py — 개인 설정 (settings.json, 없으면 기본값)"""
import json
import os

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'settings.json')
DEFAULTS = {
    'bot_depth': 12,           # 봇 최대 탐색 깊이
    'bot_time': 1.5,           # 봇 한 수 시간 제한(초)
    'tutor_depth': 12,         # 강사 최대 탐색 깊이
    'tutor_time': 2.0,         # 강사 탐색 시간 제한(초)
    'use_ai': True,            # AI(Ollama)로 문장 다듬기
    'ai_model': 'qwen3:4b-instruct',   # Ollama 모델 이름
    'auto_explain': True,      # 내가 둘 때마다 자동 평가
}


def load_settings():
    s = dict(DEFAULTS)
    if os.path.exists(PATH):
        try:
            with open(PATH, 'r', encoding='utf-8') as f:
                s.update(json.load(f))
        except (OSError, ValueError):
            pass
    return s
