"""korean.py — 한국어 조사 붙이기 (받침 판단)"""
# 숫자를 읽었을 때 받침 유무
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
    if ('가' <= ch <= '힣' and (ord(ch) - ord('가')) % 28 == 8) or ch in '178':   # ㄹ 받침
        return word + '로'
    return word + ('으로' if has_batchim(word) else '로')
