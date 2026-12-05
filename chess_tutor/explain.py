"""
explain.py — 엔진의 최선의 수·둔 수와 각 수순을 판에 두어 보며 사실(facts)을 뽑고, 기본 문장을 만든다

facts
    side, move, verdict, loss, depth : 누가 어떤 수, 평가, 최선보다 잃은 점수, 계산 깊이
    best, best_is_played             : 엔진의 최선의 수
    reasons / best_reasons           : 둔 수 / 최선의 수의 이유 [{type, ...}]
    line                             : 둔 수 뒤 예상 수순

reason 종류
    checkmate        : 체크메이트를 만든다
    check            : 체크를 건다
    captures         : 상대 기물을 잡는다 (piece, square, value, 앙파상이면 en_passant)
    fork             : 한 기물로 상대 기물 여러 개를 동시에 공격 (piece, square, targets)
    loses_material   : 수순대로 가면 내 기물을 잃는다 (piece, square, by, by_square, plies, net)
    falls_behind     : 잡히는 기물 없이 재료 점수가 줄어든다 (net)
    promotion        : 수순 중에 폰이 승진한다 (side, piece, square)
    wins_material    : 수순대로 가면 재료 점수를 얻는다 (net, piece, square)
    allows_mate      : 상대가 몇 수 뒤 체크메이트할 수 있다 (moves)
    mate_in          : 내가 몇 수 뒤 체크메이트할 수 있다 (moves)
    (조용한 수일 때)
    develops         : 뒷줄의 기물을 처음으로 꺼낸다 (piece)
    castles          : 캐슬링 (king, king_to, partner, partner_to)
    center           : 가운데 네 칸(d4 e4 d5 e5) 중 하나로 간다 (square)
    activity         : 내 기물들이 공격하는 칸 수가 바뀐다 (before, after)
"""
from chess_tutor.board import Z_EP, Z_TURN, other, sq_name
from chess_tutor.engine import MATE, mate_in, side_name
from chess_tutor.korean import has_batchim, j, j_ro

VERDICT = [(0.3, 'good', '좋은 수'), (1.0, 'inaccuracy', '아쉬운 수'), (3.0, 'mistake', '실수'),
           (float('inf'), 'blunder', '큰 실수')]
CLOSE = 0.3     # 최선과 이 점수 안쪽이면 '더 좋은 수'를 말하지 않음


def verdict_of(loss, played_is_best):
    if played_is_best:
        return 'best', '최선의 수'
    for limit, key, text in VERDICT:
        if loss <= limit:
            return key, text
    return 'blunder', '큰 실수'


class Explainer:
    def __init__(self, engine):
        self.engine = engine

    def material_balance(self, b, color):
        return self.engine.material(b, color) - self.engine.material(b, other(color))

    def describe_capture(self, b, m):
        """m이 무엇을 잡는지 (판은 m을 두기 전 상태)"""
        at = b.ep_victim if m.flag == 'ep' else m.to
        victim = b.sq[at]
        if victim is None:
            return None
        out = {'piece': b.types[victim.kind].name, 'square': sq_name(at),
               'by': b.types[b.sq[m.frm].kind].name, 'by_square': sq_name(m.frm),
               'value': self.engine.values[victim.kind]}
        if m.flag == 'ep':
            out['en_passant'] = True
        return out

    def control(self, b, color):
        """color 쪽 기물들이 공격하는 칸의 수 (겹치면 한 번)"""
        out = set()
        for s in b.where[color]:
            out |= b.attacks(s)
        return len(out)

    def fork_after(self, b, s):
        """s에 있는 기물이 공격하는 '가치 있는' 상대 기물들 (판은 수를 둔 뒤 상태)"""
        p = b.sq[s]
        my_value = self.engine.values[p.kind]
        targets = []
        for t in b.attacks(s):
            q = b.sq[t]
            if q is None or q.color == p.color:
                continue
            royal = b.types[q.kind].royal
            if royal or self.engine.values[q.kind] >= max(3.0, my_value):
                targets.append({'piece': b.types[q.kind].name, 'square': sq_name(t), 'royal': royal})
        return targets

    def line_reasons(self, b, m, line, color):
        """m을 두고 line을 따라가며 사실 모으기 (b는 바뀌지 않음)"""
        reasons, text = [], []
        start = self.material_balance(b, color)
        b = b.copy()
        cap = self.describe_capture(b, m)
        mover = b.sq[m.frm]
        before = self.control(b, color)
        b.push(m)
        after = self.control(b, color)
        t = b.types[mover.kind]
        back = 0 if color == 'w' else 7
        quiet = []
        if not mover.moved and not t.pawn and not t.royal and m.frm // 8 == back:
            quiet.append({'type': 'develops', 'piece': t.name})
        if m.flag == 'castle':
            mid = (m.frm + m.to) // 2                    # 캐슬링 짝 기물이 간 칸
            quiet.append({'type': 'castles', 'king': t.name, 'king_to': sq_name(m.to),
                          'partner': b.piece_name(mid), 'partner_to': sq_name(mid)})
        if sq_name(m.to) in ('d4', 'e4', 'd5', 'e5'):
            quiet.append({'type': 'center', 'square': sq_name(m.to)})
        if abs(after - before) >= 3:
            quiet.append({'type': 'activity', 'before': before, 'after': after})
        if cap:
            reasons.append(dict(type='captures', **cap))
        if not b.legal_moves():
            if b.in_check():
                reasons.append({'type': 'checkmate'})
            return reasons, text
        if b.in_check():
            reasons.append({'type': 'check'})
        targets = self.fork_after(b, m.to)
        if len(targets) >= 2:
            reasons.append({'type': 'fork', 'piece': b.types[mover.kind].name, 'square': sq_name(m.to),
                            'targets': targets})

        lost = None
        for i, r in enumerate(line[:6]):
            who = side_name(b.turn)
            c = self.describe_capture(b, r)
            text.append(f'{who} {b.move_text(r)}' + (f' ({c["piece"]} 잡음)' if c else ''))
            if r.promo:
                reasons.append({'type': 'promotion', 'side': who, 'piece': b.types[r.promo].name,
                                'square': sq_name(r.to), 'plies': i + 1})
            if c and b.sq[r.frm].color != color and lost is None:
                lost = dict(type='loses_material', piece=c['piece'], square=c['square'], by=c['by'],
                            by_square=c['by_square'], plies=i + 1)
            b.push(r)
        reasons += quiet
        net = round(self.material_balance(b, color) - start, 2)
        if lost is not None and net < -0.5:
            lost['net'] = net
            reasons.append(lost)
        elif net < -0.5:
            reasons.append({'type': 'falls_behind', 'net': net})
        elif net > 0.5:
            reasons.append({'type': 'wins_material', 'net': net})
        return reasons, text

    def explain(self, b, m):
        """판 b(수를 두기 전)에서 수 m을 둔 것에 대한 facts"""
        color = b.turn
        best_m, best_s, best_full = self.engine.best_move(b)
        best_line = best_full[1:]
        if m == best_m:
            played_s, played_line = best_s, best_line
        else:
            played_s, played_line = self.engine.score_move(b, m)
        loss = max(0.0, best_s - played_s)
        key, text = verdict_of(loss, m == best_m or loss < 0.05)

        reasons, line = self.line_reasons(b, m, played_line, color)
        is_mate = any(r['type'] == 'checkmate' for r in reasons)
        if played_s <= -MATE + 100:
            reasons.append({'type': 'allows_mate', 'moves': mate_in(played_s)})
        elif played_s >= MATE - 100 and not is_mate:
            reasons.append({'type': 'mate_in', 'moves': mate_in(played_s)})

        depth = self.engine.reached
        facts = {'side': side_name(color), 'move': b.move_text(m), 'verdict': key, 'verdict_text': text, 'depth': depth,
                 'loss': round(loss, 2), 'best': b.move_text(best_m), 'best_is_played': m == best_m,
                 'reasons': reasons, 'line': line, 'best_reasons': [], 'best_line': []}
        if m != best_m and loss >= CLOSE:
            br, bl = self.line_reasons(b, best_m, best_line, color)
            if best_s >= MATE - 100 and not any(r['type'] == 'checkmate' for r in br):
                br.append({'type': 'mate_in', 'moves': mate_in(best_s)})
            facts['best_reasons'], facts['best_line'] = br, bl
        return facts

    def threats(self, b):
        """지금 상대가 둘 차례라면 무엇을 노리는지 (상대의 최선의 수와 그 이유)"""
        nb = b.copy()                                    # 차례만 넘긴 국면 (해시도 맞춤)
        if nb.ep_capturable():
            nb.key ^= Z_EP[nb.ep]
        nb.ep = nb.ep_victim = None
        nb.turn = other(b.turn)
        nb.key ^= Z_TURN
        nb.keys[-1] = nb.key
        if not nb.legal_moves():
            return None
        m, s, line = self.engine.best_move(nb, depth=2)
        reasons, text = self.line_reasons(nb, m, line[1:], nb.turn)
        return {'side': side_name(nb.turn), 'move': nb.move_text(m), 'reasons': reasons, 'line': text}


# -- 기본 문장 -------------------------------------------------------------------
def reason_text(r):
    t = r['type']
    if t == 'book':
        return r['text']
    if t == 'checkmate':
        return '체크메이트예요.'
    if t == 'check':
        return '체크를 걸어요.'
    if t == 'captures':
        how = ' 앙파상으로' if r.get('en_passant') else ''
        return f'{r["square"]}의 {j(r["piece"], "을를")}{how} 잡아요 (+{r["value"]:.1f}점).'
    if t == 'fork':
        names = ', '.join(f'{x["square"]}의 {x["piece"]}' for x in r['targets'])
        return f'{r["square"]}의 {j(r["piece"], "이가")} {j(names, "을를")} 동시에 공격해요 (포크).'
    if t == 'loses_material':
        return (f'{r["plies"]}수 뒤 상대 {r["by_square"]}의 {j(r["by"], "이가")} {r["square"]}의 {j(r["piece"], "을를")} 잡아서, '
                f'수순이 끝나면 {abs(r["net"]):.1f}점 손해예요.')
    if t == 'falls_behind':
        return f'수순이 끝나면 {abs(r["net"]):.1f}점 손해예요.'
    if t == 'promotion':
        return f'{r["plies"]}수 뒤 {r["side"]} 폰이 {r["square"]}에서 {j_ro(r["piece"])} 승진해요.'
    if t == 'develops':
        return f'뒷줄의 {j(r["piece"], "을를")} 처음으로 꺼내요 (전개).'
    if t == 'castles':
        return (f'캐슬링해요: {j(r["king"], "은는")} {j_ro(r["king_to"])}, '
                f'{j(r["partner"], "은는")} {j_ro(r["partner_to"])} 옮겨요.')
    if t == 'center':
        return f'가운데 칸 {r["square"]}를 차지해요.' if not has_batchim(r["square"]) else f'가운데 칸 {r["square"]}을 차지해요.'
    if t == 'activity':
        more = '늘어요' if r['after'] > r['before'] else '줄어요'
        return f'내 기물들이 공격하는 칸이 {r["before"]}칸에서 {r["after"]}칸으로 {more}.'
    if t == 'wins_material':
        return f'수순이 끝나면 {r["net"]:.1f}점 이득이에요.'
    if t == 'allows_mate':
        return f'상대가 {r["moves"]}수 안에 체크메이트할 수 있게 돼요.'
    if t == 'mate_in':
        return f'{r["moves"]}수 안에 체크메이트할 수 있어요.'
    return ''


def template(facts):
    """facts → 기본 설명 문장"""
    if facts['verdict'] == 'book' and facts['book'].get('engine_loss'):
        extra = f' (엔진의 얕은 계산으로는 {facts["loss"]:.1f}점 손해 — 오프닝 이론과 다를 수 있어요)'
    elif facts['verdict'] in ('best', 'book'):
        extra = ''
    elif facts['loss'] < CLOSE:
        extra = ' (최선과 거의 같음)'
    elif facts['loss'] >= 100:
        extra = ' (체크메이트 수순을 놓치거나 허용함)'
    else:
        extra = f' (최선보다 {facts["loss"]:.1f}점 손해)'
    lines = [f'{facts["side"]} {facts["move"]}: {facts["verdict_text"]}{extra}']
    for r in facts['reasons']:
        lines.append('· ' + reason_text(r))
    if facts.get('book'):                                 # 오프닝 데이터 기준 평가
        bk = facts['book']
        if bk['in_book']:
            lines.append(f'· 오프닝 데이터에 있는 수예요{" (" + bk["name"] + ")" if bk.get("name") else ""}.')
            if bk.get('usual'):
                usual = bk['usual'] + (f' ({bk["usual_name"]})' if bk.get('usual_name') else '')
                lines.append(f'· 데이터에서 이어지는 줄이 가장 많은 수는 {usual}예요.')
        else:
            usual = bk['usual'] + (f' ({bk["usual_name"]})' if bk.get('usual_name') else '')
            lines.append(f'· 오프닝 데이터에 있는 수는 아니에요. 데이터에서 이어지는 줄이 가장 많은 수: {usual}')
    if not facts['best_is_played'] and facts['loss'] >= CLOSE and facts['verdict'] != 'book':
        lines.append(f'더 좋은 수: {facts["best"]}')
        for r in facts['best_reasons']:
            lines.append('  · ' + reason_text(r))
    if facts['line']:
        lines.append('예상 수순: ' + ' → '.join(facts['line'][:4]))
    if facts.get('depth'):
        lines.append(f'(엔진이 {facts["depth"]}수 앞까지 계산했어요)')
    if facts.get('opening'):                              # 이 수로 들어간 오프닝
        lines.append(f'오프닝: {facts["opening"]["title"]}')
    return '\n'.join(lines)
