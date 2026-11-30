"""settings.py — 개인 설정 (settings.json, 없으면 기본값)"""
import json
import os

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'settings.json')
DEFAULTS = {
    'variant': 'standard',     # chess_tutor/data/variants/ 안의 파일 이름
    'bot_depth': 2,            # 봇이 몇 수 앞까지 보는지 (3이면 더 강하지만 느림)
    'tutor_depth': 2,          # 강사가 설명할 때 몇 수 앞까지 보는지
    'use_ai': True,            # 오픈소스 AI(Ollama)로 문장 다듬기
    'ai_model': 'qwen3:4b',
    'auto_explain': True,      # 내가 둘 때마다 자동으로 평가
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


def save_settings(s):
    with open(PATH, 'w', encoding='utf-8') as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
