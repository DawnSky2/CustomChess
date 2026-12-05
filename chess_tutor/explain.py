"""
explain.py — 엔진의 최선의 수·둔 수와 각 수순을 판에 두어 보며 사실(facts)을 뽑고, 기본 문장을 만든다

facts
    side, move, verdict, loss, depth : 누가 어떤 수, 평가, 최선보다 잃은 점수, 계산 깊이
    best, best_is_played             : 엔진의 최선의 수
    reasons / best_reasons           : 둔 수 / 최선의 수의 이유 [{type, ...}]
    line                             : 둔 수 뒤 예상 수순
    before_after                     : 움직인 기물이 공격하는 칸 수 (전 → 후)와 새로 노리는 상대 기물
    plan                             : [설명]에 쓰는 안내 [{type: next_move / undeveloped / plan_castle, ...}]
    (coach.py가 붙임) book, opening, opening_line, opening_idea : 오프닝 데이터 평가, 오프닝 이름, 오프닝 수순, 아이디어 카드

reason 종류
    checkmate        : 체크메이트를 만든다
    check            : 체크를 건다 (replies: 상대가 둘 수 있는 수의 개수)
    captures         : 상대 기물을 잡는다 (piece, square, value, 앙파상이면 en_passant)
    fork             : 한 기물로 상대 기물 여러 개를 동시에 공격 (piece, square, targets)
    pin              : 상대 기물을 묶는다 (piece, square, behind, behind_square, royal)
    threatens        : 새로 상대 기물을 위협한다 (piece, square, by, by_square)
    defends          : 위협받던 내 기물을 지키거나 피신시킨다 (piece, square, to, escaped, by, by_square)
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
    opens_line       : 다른 내 기물의 길이 열린다 (piece, square, before, after)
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

    def attacker_value(self, b, s):
        """잡으러 오는 기물의 가치 (킹은 지켜진 기물을 잡을 수 없으므로 무한대)"""
        p = b.sq[s]
        return float('inf') if b.types[p.kind].royal else self.engine.values[p.kind]

    def attack_map(self, b):
        """{색: {칸: [그 칸을 공격하는 기물 칸, ...]}}"""
        out = {'w': {}, 'b': {}}
        for c in 'wb':
            for a in b.where[c]:
                for t in b.attacks(a):
                    out[c].setdefault(t, []).append(a)
        return out

    def threatened(self, b, color):
        """color 쪽 기물 중 위협받는 것 (지켜지지 않았거나 더 싼 기물에게 공격받음) → {칸: 공격하는 기물 칸}"""
        amap = self.attack_map(b)
        out = {}
        for s in b.where[color]:
            p = b.sq[s]
            att = amap[other(color)].get(s)
            if not att or b.types[p.kind].royal:
                continue
            by = min(att, key=lambda a: self.attacker_value(b, a))
            if s not in amap[color] or self.attacker_value(b, by) < self.engine.values[p.kind] - 0.5:
                out[s] = by
        return out

    def pins(self, b, s):
        """s의 기물이 묶는 상대 기물들: 앞의 기물을 치우면 뒤의 킹이나 룩 이상의 더 비싼 기물이 공격받음 (판은 수를 둔 뒤)"""
        p = b.sq[s]
        seen = b.attacks(s)
        out = []
        for t in seen:
            q = b.sq[t]
            if q is None or q.color == p.color or b.types[q.kind].royal:
                continue
            b.sq[t] = None
            behind = b.attacks(s) - seen
            b.sq[t] = q
            for u in behind:
                r = b.sq[u]
                if r is None or r.color == p.color:
                    continue
                royal = b.types[r.kind].royal
                worth = self.engine.values[r.kind]
                if royal or (worth >= 4.5 and worth > self.engine.values[q.kind] + 0.5):
                    out.append({'type': 'pin', 'piece': b.types[q.kind].name, 'square': sq_name(t),
                                'behind': b.types[r.kind].name, 'behind_square': sq_name(u), 'royal': royal})
        return out

    def quiet_reasons(self, b, m, color):
        """조용한 이유: 전개, 캐슬링, 중앙, 길 열기, 활동성 (판은 m을 두기 전, 바뀌지 않음)"""
        mover = b.sq[m.frm]
        t = b.types[mover.kind]
        back = 0 if color == 'w' else 7
        out = []
        if not mover.moved and not t.pawn and not t.royal and m.frm // 8 == back:
            out.append({'type': 'develops', 'piece': t.name})
        nb = b.copy()
        nb.push(m)
        if m.flag == 'castle':
            mid = (m.frm + m.to) // 2                    # 캐슬링 짝 기물이 간 칸
            out.append({'type': 'castles', 'king': t.name, 'king_to': sq_name(m.to),
                        'partner': nb.piece_name(mid), 'partner_to': sq_name(mid)})
        if sq_name(m.to) in ('d4', 'e4', 'd5', 'e5'):
            out.append({'type': 'center', 'square': sq_name(m.to)})
        if m.flag != 'castle':                           # 다른 기물의 길이 열림 (가장 많이 늘어난 것 하나)
            gain = []
            for s in b.where[color]:
                q = b.sq[s]
                if s == m.frm or b.types[q.kind].pawn or b.types[q.kind].royal:
                    continue
                before, after = len(b.attacks(s)), len(nb.attacks(s))
                if after - before >= 2:
                    gain.append((after - before, s, before, after))
            if gain:
                _, s, before, after = max(gain)
                out.append({'type': 'opens_line', 'piece': b.piece_name(s), 'square': sq_name(s),
                            'before': before, 'after': after})
        before, after = self.control(b, color), self.control(nb, color)
        if abs(after - before) >= 3:
            out.append({'type': 'activity', 'before': before, 'after': after})
        return out

    def line_reasons(self, b, m, line, color):
        """m을 두고 line을 따라가며 사실 모으기 (b는 바뀌지 않음)"""
        reasons, text = [], []
        start = self.material_balance(b, color)
        quiet = self.quiet_reasons(b, m, color)
        b = b.copy()
        cap = self.describe_capture(b, m)
        mover = b.sq[m.frm]
        mine_before = sorted(((self.engine.values[b.sq[s].kind], s, by, b.piece_name(by))
                              for s, by in self.threatened(b, color).items()), reverse=True)
        theirs_before = self.threatened(b, other(color))
        b.push(m)
        if cap:
            reasons.append(dict(type='captures', **cap))
        replies = b.legal_moves()
        if not replies:
            if b.in_check():
                reasons.append({'type': 'checkmate'})
            return reasons, text
        if b.in_check():
            reasons.append({'type': 'check', 'replies': len(replies)})
        targets = self.fork_after(b, m.to)
        if len(targets) >= 2:
            reasons.append({'type': 'fork', 'piece': b.types[mover.kind].name, 'square': sq_name(m.to),
                            'targets': targets})
        if m.flag != 'castle':
            reasons += self.pins(b, m.to)[:1]
        forked = {x['square'] for x in targets} if len(targets) >= 2 else set()
        theirs = self.threatened(b, other(color))
        new = [s for s in theirs if s not in theirs_before and sq_name(s) not in forked]
        for s in sorted(new, key=lambda s: -self.engine.values[b.sq[s].kind])[:2]:
            reasons.append({'type': 'threatens', 'piece': b.piece_name(s), 'square': sq_name(s),
                            'by': b.piece_name(theirs[s]), 'by_square': sq_name(theirs[s])})
        mine = self.threatened(b, color)
        for _, s, by, by_name in mine_before[:2]:       # 위협받던 내 기물이 안전해짐
            now = m.to if s == m.frm else s
            p = b.sq[now]
            if p is None or p.color != color or now in mine or by == m.to:   # 공격하던 기물을 잡은 경우는 captures
                continue
            reasons.append({'type': 'defends', 'piece': b.piece_name(now), 'square': sq_name(s), 'to': sq_name(now),
                            'escaped': s == m.frm, 'by': by_name, 'by_square': sq_name(by)})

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
        facts['before_after'] = self.before_after(b, m)
        facts['plan'] = self.plan(b, m, played_line, color)
        return facts

    def before_after(self, b, m):
        """움직인 기물: 원래 칸과 새 칸에서 공격하는 칸 수, 새로 노리는 상대 기물 (캐슬링·변화 없음이면 None)"""
        if m.flag == 'castle':
            return None
        p = b.sq[m.frm]
        before = b.attacks(m.frm)
        nb = b.copy()
        nb.push(m)
        after = nb.attacks(m.to)
        targets = [f'{sq_name(t)}의 {nb.piece_name(t)}' for t in sorted(after - before)
                   if nb.sq[t] is not None and nb.sq[t].color != p.color]
        if len(before) == len(after) and not targets:
            return None
        return {'piece': b.types[p.kind].name, 'from': sq_name(m.frm), 'to': sq_name(m.to),
                'before': len(before), 'after': len(after), 'targets': targets[:3]}

    def plan(self, b, m, line, color):
        """다음 계획: 엔진 예상 수순의 내 다음 수, 아직 안 나온 기물, 캐슬링 (판 b는 바뀌지 않음)"""
        out = []
        nb = b.copy()
        nb.push(m)
        if not nb.legal_moves():
            return out
        if len(line) >= 2:                               # 상대 응수 다음 내 수
            reply, mine = line[0], line[1]
            text = nb.move_text(reply)
            nb.push(reply)
            why = self.quiet_reasons(nb, mine, color)
            cap = self.describe_capture(nb, mine)
            if cap:
                why.insert(0, dict(type='captures', **cap))
            out.append({'type': 'next_move', 'reply': text, 'move': nb.move_text(mine),
                        'reasons': [r for r in why if r['type'] != 'activity'][:2]})
            nb.pop()
        if len(nb.history) < 40:                         # 오프닝~초반 중반
            back = 0 if color == 'w' else 7
            idle = [f'{sq_name(s)}의 {nb.piece_name(s)}' for s in sorted(nb.where[color])
                    if nb.sq[s].kind in self.engine.minor and not nb.sq[s].moved and s // 8 == back]
            if idle:
                out.append({'type': 'undeveloped', 'pieces': idle})
            kings = [s for s in nb.where[color] if nb.types[nb.sq[s].kind].castle and not nb.sq[s].moved]
            partners = [s for s in nb.where[color] if nb.types[nb.sq[s].kind].castle_partner and not nb.sq[s].moved]
            if kings and partners and not nb.in_check():
                out.append({'type': 'plan_castle'})
        return out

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
        if r.get('replies'):
            return f'체크를 걸어요. 상대가 둘 수 있는 수는 {r["replies"]}가지뿐이에요.'
        return '체크를 걸어요.'
    if t == 'pin':
        if r['royal']:
            return (f'{r["square"]}의 {j(r["piece"], "을를")} 묶어요 (핀): 움직이면 뒤의 {r["behind_square"]}의 '
                    f'{j(r["behind"], "이가")} 공격받아서 움직일 수 없어요.')
        return (f'{r["square"]}의 {j(r["piece"], "을를")} 묶어요 (핀): 움직이면 뒤의 {r["behind_square"]}의 '
                f'{j(r["behind"], "이가")} 공격받아요.')
    if t == 'threatens':
        return (f'{r["by_square"]}의 {j_ro(r["by"])} {r["square"]}의 {j(r["piece"], "을를")} 노려요. '
                f'상대는 지키거나 피해야 해요.')
    if t == 'defends':
        if r['escaped']:
            return (f'{r["by_square"]}의 {r["by"]}에게 공격받던 {j(r["piece"], "을를")} {j_ro(r["to"])} 피신시켜요.')
        return f'{r["by_square"]}의 {r["by"]}에게 공격받던 {r["square"]}의 {j(r["piece"], "을를")} 지켜요.'
    if t == 'opens_line':
        return (f'{r["square"]}의 {r["piece"]} 길이 열려요 (공격하는 칸 {r["before"]}칸 → {r["after"]}칸).')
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


TACTICS = ('checkmate', 'check', 'captures', 'fork', 'pin', 'threatens', 'defends')
STRATEGY = ('develops', 'castles', 'center', 'opens_line', 'activity')


def plan_text(p):
    if p['type'] == 'next_move':
        why = ' — ' + ' '.join(reason_text(r) for r in p['reasons']) if p['reasons'] else ''
        return f'상대가 {j_ro(p["reply"])} 받으면 다음 수는 {p["move"]}{why}'
    if p['type'] == 'undeveloped':
        return '아직 나오지 않은 기물: ' + ', '.join(p['pieces']) + ' (전개할 차례를 생각해 보세요)'
    if p['type'] == 'plan_castle':
        return '킹이 아직 처음 자리에 있어요. 캐슬링으로 킹을 안전하게 하는 것도 생각해 보세요.'
    return ''


def sequence(label, moves):
    """'라벨: 백 Nf3 → 흑 Nc6 ...' (마지막 수가 체크메이트면 라벨 앞에 (체크메이트))"""
    if moves and moves[-1].split(' (')[0].endswith('#'):
        label = '(체크메이트)' if label == '예상 수순' else f'(체크메이트) {label}'
    return f'· {label}: ' + ' → '.join(moves)


def template(facts):
    """facts → 기본 설명 문장: 평가 / [왜?] / [전 → 후] / [이어지는 수순] / [설명]"""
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
    played = f'{facts["side"]} {facts["move"]}'
    lines = [f'{played}: {facts["verdict_text"]}{extra}']
    reasons = facts['reasons']
    tactics = [r for r in reasons if r['type'] in TACTICS]
    strategy = [r for r in reasons if r['type'] in STRATEGY]
    results = [r for r in reasons if r['type'] not in TACTICS + STRATEGY]
    ba = facts.get('before_after')
    if ba:                                                # 전 → 후 칸 수가 있으면 전체 활동성은 생략
        strategy = [r for r in strategy if r['type'] != 'activity']
    bk = facts.get('book')
    better = not facts['best_is_played'] and facts['loss'] >= CLOSE and facts['verdict'] != 'book'

    lines.append('[왜?]')                                 # 이 수의 목적
    lines += ['· 전술: ' + reason_text(r) for r in tactics]
    lines += ['· 전략: ' + reason_text(r) for r in strategy]
    if bk and bk['in_book']:
        lines.append(f'· 오프닝 데이터에 있는 수예요{" (" + bk["name"] + ")" if bk.get("name") else ""}.')
    if not tactics and not strategy and not (bk and bk['in_book']):
        lines.append('· 눈에 띄는 전술·전략 이유는 찾지 못했어요 (평가는 엔진 점수 기준이에요).')

    if ba:                                                # 원래 칸 → 새 칸
        lines.append('[전 → 후]')
        text = f'· {ba["from"]}의 {ba["piece"]} → {ba["to"]}: 공격하는 칸 {ba["before"]}칸 → {ba["after"]}칸'
        if ba['targets']:
            text += '. 새로 노리는 상대 기물: ' + ', '.join(ba['targets'])
        lines.append(text + '.')

    lines.append('[이어지는 수순]')                         # 수순만
    line = facts['line'] if facts['line'] and facts['line'][-1].split(' (')[0].endswith('#') else facts['line'][:4]
    lines.append(sequence('예상 수순', [played] + line))
    if better:
        best = [f'{facts["side"]} {facts["best"]}'] + facts['best_line'][:4]
        lines.append(sequence('더 좋은 수', best))
    ol = facts.get('opening_line')
    if ol:
        lines.append(sequence(ol['name'].replace(': ', ' · '), [played] + ol['moves']))

    info = ['· ' + reason_text(r) for r in results]        # 그 밖의 설명
    if better:
        info.append(f'· 더 좋은 수 {facts["best"]}의 이유:')
        info += ['  · ' + reason_text(r) for r in facts['best_reasons'] if r['type'] != 'activity']
    if bk and bk['in_book'] and bk.get('usual'):
        usual = bk['usual'] + (f' ({bk["usual_name"]})' if bk.get('usual_name') else '')
        info.append(f'· 데이터에서 이어지는 줄이 가장 많은 수는 {usual}예요.')
    elif bk and not bk['in_book']:
        usual = bk['usual'] + (f' ({bk["usual_name"]})' if bk.get('usual_name') else '')
        info.append(f'· 오프닝 데이터에 있는 수는 아니에요. 데이터에서 이어지는 줄이 가장 많은 수: {usual}')
    if ol:
        info.append(f'· 위 오프닝 수순은 데이터의 다음 수 중 엔진 평가가 {facts["side"]}에게 가장 좋은 줄이에요.')
    info += ['· ' + plan_text(p) for p in facts.get('plan', [])]
    idea = facts.get('opening_idea')
    if idea:
        info.append(f'· {idea["name_ko"]}의 아이디어: ' + ' '.join(idea['ideas']))
    if facts.get('opening'):                              # 이 수로 들어간 오프닝
        info.append(f'· 오프닝: {facts["opening"]["title"]}')
    if facts.get('depth'):
        info.append(f'· 엔진이 {facts["depth"]}수 앞까지 계산했어요.')
    lines += ['[설명]'] + info
    if idea:
        lines.append('출처: ' + ' · '.join(idea['sources']))
    return '\n'.join(lines)
