#!/usr/bin/env python3
"""美斯特老師 100 首視譜練習曲生成器。

視譜（初見）練習的重點是「看一眼就能拉」，所以和練習曲不同：
曲子短（8～16 小節）、一首只加一兩個新要素，並依固定的學習進度由淺入深：

  第 1 級（1–17）  G、D 大調；四分、二分、全音符；音域在一把位內
  第 2 級（18–34） 加入 C、F 大調與 E 小調；八分音符、附點、休止；弱與強
  第 3 級（35–50） 十六分音符、切分、6/8 拍；A 大調、D 小調；連弓、頓弓
  第 4 級（51–67） B♭ 大調、三連音、延音線、重音、倚音、波音、少量變化音
  第 5 級（68–84） 16 小節；E、E♭ 大調、3/8 拍、顫音、較多變化音與換把
  第 6 級（85–100）5/8、7/8、12/8 與變換拍子；高把位、六連音、快速音型

執行：python3 etudes/sight.py
輸出：etudes/sight.json 與 etudes/midi/sv_NNN.mid（同一份程式每次生成的旋律都相同）
"""
import json
import os
import random

from compose import BRAND, HERE, Composer, entry, write_midi

COUNT = 100


def level_of(i):
    return min(6, 1 + i * 6 // COUNT)


# 每一級的素材：調、拍號、速度範圍、小節數、最高音、節奏型、技巧比例、力度
LEVELS = {
    1: dict(keys=[('G', 'maj'), ('D', 'maj')],
            times=['4/4', '2/4', '3/4'], tempo=(60, 72), bars=8, hi=76,
            rhy={'q': 5, 'h': 2, 'ee': 1}, tech=dict(slur=.08, leap=.12), dyn=[['mf'], ['mf', 'p']]),
    2: dict(keys=[('G', 'maj'), ('D', 'maj'), ('C', 'maj'), ('F', 'maj'), ('E', 'min')],
            times=['4/4', '2/4', '3/4'], tempo=(66, 80), bars=8, hi=79,
            rhy={'q': 3, 'ee': 3, 'h': 1, 'dqe': 1, 're': 1, 'es': 1},
            tech=dict(slur=.25, stac=.05, tie=.04, leap=.18), dyn=[['mf', 'p'], ['mf', 'f'], ['p', 'f']]),
    3: dict(keys=[('G', 'maj'), ('D', 'maj'), ('F', 'maj'), ('C', 'maj'), ('A', 'maj'), ('D', 'min')],
            times=['2/4', '4/4', '3/4', '6/8'], tempo=(72, 88), bars=12, hi=81,
            rhy={'ee': 3, 'q': 2, 'ssss': 1, 'ess': 1, 'sse': 1, 'es': 1, 're': 1, 'syn': 1,
                 'c_eee': 3, 'c_qe': 3, 'c_dq': 1},
            tech=dict(slur=.35, stac=.1, acc=.05, gr=.03, leap=.22), dyn=[['mf', 'p', 'f']]),
    4: dict(keys=[('G', 'maj'), ('D', 'maj'), ('Bb', 'maj'), ('F', 'maj'), ('A', 'maj'), ('E', 'min')],
            times=['2/4', '4/4', '3/4', '6/8'], tempo=(76, 96), bars=12, hi=84,
            rhy={'ssss': 2, 'ee': 2, 'es': 2, 'ess': 2, 'sse': 2, 'q': 1, 'trip': 1, 'rs': 1,
                 'c_eee': 2, 'c_qe': 2, 'c_ssee': 2, 'c_dq': 1},
            tech=dict(slur=.4, stac=.12, acc=.08, gr=.05, mo=.03, tie=.05, chrom=.04, leap=.25),
            dyn=[['mf', 'p', 'f'], ['p', 'mf', 'f']]),
    5: dict(keys=[('D', 'maj'), ('Bb', 'maj'), ('E', 'maj'), ('Eb', 'maj'), ('A', 'maj'), ('G', 'maj'), ('A', 'min')],
            times=['2/4', '4/4', '3/4', '6/8', '3/8'], tempo=(80, 108), bars=16, hi=86,
            rhy={'ssss': 3, 'es': 2, 'ess': 2, 'sse': 2, 'ee': 2, 'trip': 1, 'rs': 1, 'q': 1,
                 'c_ssee': 3, 'c_eee': 2, 'c_qe': 2, 'c_6s': 1},
            tech=dict(slur=.4, stac=.12, acc=.1, gr=.06, tr=.04, mo=.03, chrom=.07, leap=.28),
            dyn=[['mf', 'p', 'f', 'ff'], ['p', 'mf', 'f']]),
    6: dict(keys=[('Eb', 'maj'), ('E', 'maj'), ('Bb', 'maj'), ('A', 'maj'), ('D', 'maj'), ('C', 'maj'), ('G', 'min')],
            times=['5/8', '7/8', '12/8', ['3/4', '2/4'], ['4/4', '3/4'], '2/4'], tempo=(88, 120), bars=16, hi=88,
            rhy={'ssss': 4, 'ess': 2, 'sse': 2, 'es': 2, 'ee': 2, 'trip': 1, 'sext': 1, 'q': 1,
                 'c_ssee': 3, 'c_eee': 2, 'c_qe': 2, 'c_6s': 2},
            tech=dict(slur=.4, stac=.12, acc=.12, gr=.06, tr=.05, mo=.04, chrom=.1, fig=.4, leap=.3),
            dyn=[['f', 'p', 'mf', 'ff'], ['mf', 'pp', 'f']]),
}
COMPOUND = ('3/8', '6/8', '12/8', '5/8', '7/8')


def profile(i):
    lv = level_of(i)
    L = LEVELS[lv]
    rng = random.Random(77 + i * 131)
    first = min(k for k in range(COUNT) if level_of(k) == lv)
    j = i - first  # 級內序號：依序輪替調與拍號，讓每一級都練到各種組合
    key, mode = L['keys'][j % len(L['keys'])]
    time = L['times'][(j // len(L['keys']) + j) % len(L['times'])]
    lo, hi_t = L['tempo']
    tempo = int(round((lo + (hi_t - lo) * j / 16) / 2) * 2)
    rhy = dict(L['rhy'])
    if not isinstance(time, list) and time in COMPOUND:
        tempo = int(round(tempo * .62 / 2) * 2)  # 複拍子：以附點四分為一拍，速度放慢
        mark = f'♪={tempo * 2}'
        if time in ('5/8', '7/8'):
            rhy.update({'ee': 2, 'q': 1})
    else:
        mark = None
        rhy = {k: v for k, v in rhy.items() if not k.startswith('c_')}
    if time == '3/4' or (isinstance(time, list) and '3/4' in time):
        rhy.setdefault('dh', 1 if lv <= 2 else 0)
    if time == '4/4' and lv == 1:
        rhy['w'] = 1
    rhy = {k: v for k, v in rhy.items() if v}
    p = {'src': 1000 + i, 'key': key, 'mode': mode, 'time': time, 'tempo': tempo, 'bars': L['bars'],
         'hi': L['hi'], 'rhy': rhy, 'dyn': L['dyn'][j % len(L['dyn'])]}
    if mark:
        p['tempo_mark'] = mark
    p.update(L['tech'])
    if isinstance(time, list):  # 變換拍子：小節數取拍號循環的整數倍
        p['bars'] = L['bars'] - L['bars'] % len(time)
    if lv >= 4 and rng.random() < .3:
        p['rit'] = 1
    return p


def main():
    os.makedirs(os.path.join(HERE, 'midi'), exist_ok=True)
    out = []
    for i in range(COUNT):
        num, lv = i + 1, level_of(i)
        c = Composer(profile(i)).compose()
        c.analyse()
        title = f'美斯特視譜練習 第{num}首'
        mid = f'sv_{num:03d}.mid'
        write_midi(os.path.join(HERE, 'midi', mid), c, title, num,
                   label=f'{BRAND} 視譜練習 第{num}首 / Meister Sight-reading {num}')
        e = entry(c, num, lv, title, f'v{num:03d}', 'etudes/midi/' + mid)
        out.append(e)
        p = c.p
        print(f"#{num:3d} lv{lv} {p['key']:2s}{p['mode']} {str(p['time']):18s} ♩{p['tempo']:3d} bars{len(c.meters_):3d} "
              f"notes{len(e['notes']):4d} hi{c.meta['hi']} score{c.meta['score']:6.2f} {e['focus']}")
    json.dump({'brand': BRAND, 'version': 1, 'count': len(out), 'etudes': out},
              open(os.path.join(HERE, 'sight.json'), 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))


if __name__ == '__main__':
    main()
