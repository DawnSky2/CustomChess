"""
build_openings.py — Lichess 오프닝 데이터(a.tsv ~ e.tsv)를 chess_tutor/data/openings.tsv로 변환

데이터: https://github.com/lichess-org/chess-openings (CC0 1.0)
SAN 기보(Nf3, O-O)를 uci 수(g1f3)로 바꿔 eco · name · pgn · moves 열로 저장한다.
사용: python tools/build_openings.py <a.tsv가 있는 폴더>
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from chess_tutor.board import Board, sq_name  # noqa: E402
from chess_tutor.pieces import load_pieces  # noqa: E402

SAN = re.compile(r'^([KQRBN])?([a-h])?([1-8])?x?([a-h][1-8])(?:=([QRBN]))?$')


def san_to_move(b, san):
    """SAN 한 수 → 이 판의 Move"""
    san = san.rstrip('+#!?')
    legal = b.legal_moves()
    if san in ('O-O', 'O-O-O'):
        file = 'g' if san == 'O-O' else 'c'
        found = [m for m in legal if m.flag == 'castle' and sq_name(m.to)[0] == file]
    else:
        piece, f, r, to, promo = SAN.match(san).groups()
        piece = piece or 'P'
        found = [m for m in legal
                 if b.sq[m.frm].kind == piece and sq_name(m.to) == to and m.promo == promo
                 and (f is None or sq_name(m.frm)[0] == f) and (r is None or sq_name(m.frm)[1] == r)]
    if len(found) != 1:
        raise ValueError(f'{san}: {len(found)} matches')
    return found[0]


def uci(m):
    return sq_name(m.frm) + sq_name(m.to) + (m.promo.lower() if m.promo else '')


def convert(pgn, types):
    b = Board('standard', types)
    out = []
    for tok in pgn.split():
        if tok.endswith('.'):
            continue
        m = san_to_move(b, tok)
        out.append(uci(m))
        b.push(m)
    return out


def main(src):
    types = load_pieces(custom=False)
    rows = []
    for v in 'abcde':
        with open(os.path.join(src, f'{v}.tsv'), encoding='utf-8') as f:
            next(f)
            for line in f:
                eco, name, pgn = line.rstrip('\n').split('\t')
                rows.append((eco, name, pgn, ' '.join(convert(pgn, types))))
    dst = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'chess_tutor', 'data', 'openings.tsv')
    with open(dst, 'w', encoding='utf-8', newline='\n') as f:
        f.write('# Lichess chess-openings (https://github.com/lichess-org/chess-openings), CC0 1.0\n')
        f.write('eco\tname\tpgn\tmoves\n')
        for r in rows:
            f.write('\t'.join(r) + '\n')
    print(f'{len(rows)} openings → {dst}')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit('사용: python tools/build_openings.py <a.tsv ~ e.tsv가 있는 폴더>')
    main(sys.argv[1])
