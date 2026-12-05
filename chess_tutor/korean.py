"""korean.py — 한국어 조사 붙이기 (받침 판단). 기물 이름(퀸, C1)과 칸 이름(e4)에 씀"""
# 숫자는 읽는 소리로: 영(ㅇ) 일(ㄹ) 이 삼(ㅁ) 사 오 육(ㄱ) 칠(ㄹ) 팔(ㄹ) 구
DIGIT_BATCHIM = {'0': True, '1': True, '2': False, '3': True, '4': False, '5': False, '6': True, '7': True,
                 '8': True, '9': False}


def has_batchim(word):
    """마지막 글자에 받침이 있는지 (한글은 유니코드 계산, 숫자는 읽는 소리로)"""
    ch = word.strip()[-1]
    if '가' <= ch <= '힣':
        return (ord(ch) - ord('가')) % 28 != 0
    return DIGIT_BATCHIM.get(ch, False)


def j(word, pair):
    """조사 붙이기: j('퀸', '을를') → '퀸을', j('나이트', '이가') → '나이트가'"""
    return word + (pair[0] if has_batchim(word) else pair[1])


def j_ro(word):
    """(으)로: 받침이 없거나 ㄹ받침이면 '로', 아니면 '으로'"""
    ch = word.strip()[-1]
    if ('가' <= ch <= '힣' and (ord(ch) - ord('가')) % 28 == 8) or ch in '178':   # ㄹ 받침 (일, 칠, 팔 포함)
        return word + '로'
    return word + ('으로' if has_batchim(word) else '로')
