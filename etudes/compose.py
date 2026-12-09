#!/usr/bin/env python3
"""美斯特二胡老師 — 練習曲生成器

讀 source_profiles.json（原教材每一首的難度特徵），為每一份檔案創作一首全新的
二胡練習曲，依難易度排序後輸出：
  etudes.json         App 使用的樂譜資料（音高、時值、力度、運弓與裝飾記號）
  midi/mst_XXX.mid    可播放的 MIDI（力度＝velocity，漸強漸弱＝CC11 表情控制）

旋律完全由演算法依「樂句結構＋動機發展＋音型模進」創作，不抄錄原曲。
同一份檔案配同一個 seed，每次產生的結果相同。

用法： python3 etudes/compose.py
"""
import json, math, os, random, struct
from fractions import Fraction as F

HERE = os.path.dirname(os.path.abspath(__file__))
BRAND = '美斯特二胡老師'

SCALES = {'maj': [0, 2, 4, 5, 7, 9, 11], 'min': [0, 2, 3, 5, 7, 8, 10],
          'dor': [0, 2, 3, 5, 7, 9, 10], 'mix': [0, 2, 4, 5, 7, 9, 10]}
TONIC = {'C': 60, 'D': 62, 'Eb': 63, 'E': 64, 'F': 65, 'G': 67, 'A': 69, 'Bb': 70}
# 調號（升為正、降為負）：以調式的實際音階算出
KS_MAJ = {'C': 0, 'G': 1, 'D': 2, 'A': 3, 'E': 4, 'F': -1, 'Bb': -2, 'Eb': -3}
MODE_SHIFT = {'maj': 0, 'min': -3, 'dor': -2, 'mix': -1}
MODE_ZH = {'maj': '大調', 'min': '小調', 'dor': '商調式', 'mix': '徵調式'}
LOW = 62  # 內弦空弦 D4

VEL = {'pp': 38, 'p': 52, 'mp': 66, 'mf': 80, 'f': 96, 'ff': 110}
DYN_ORDER = ['pp', 'p', 'mp', 'mf', 'f', 'ff']

# ---- 節奏型（以四分音符＝1）。負數＝休止符 ----
CELLS = {
    'q': [1], 'ee': [F(1, 2)] * 2, 'es': [F(3, 4), F(1, 4)], 'ssss': [F(1, 4)] * 4,
    'ess': [F(1, 2), F(1, 4), F(1, 4)], 'sse': [F(1, 4), F(1, 4), F(1, 2)],
    'ses': [F(1, 4), F(1, 2), F(1, 4)], 're': [-F(1, 2), F(1, 2)],
    'rs': [-F(1, 4), F(1, 4), F(1, 4), F(1, 4)], 'trip': [F(1, 3)] * 3, 'sext': [F(1, 6)] * 6,
    # 兩拍
    'h': [2], 'dqe': [F(3, 2), F(1, 2)], 'syn': [F(1, 2), 1, F(1, 2)],
    # 三拍、四拍
    'dh': [3], 'w': [4],
    # 複拍子（一拍＝附點四分）
    'c_eee': [F(1, 2)] * 3, 'c_qe': [1, F(1, 2)], 'c_ssee': [F(1, 4), F(1, 4), F(1, 2), F(1, 2)],
    'c_6s': [F(1, 4)] * 6, 'c_rest': [-F(1, 4), F(1, 4), F(1, 4), F(1, 4), F(1, 2)], 'c_dq': [F(3, 2)],
}
SIG = {'2/4': [1, 1], '3/4': [1, 1, 1], '4/4': [1, 1, 1, 1], '3/8': [F(3, 2)], '6/8': [F(3, 2), F(3, 2)],
       '12/8': [F(3, 2)] * 4, '5/8': [1, F(3, 2)], '7/8': [1, 1, F(3, 2)]}  # 5/8＝2+3、7/8＝2+2+3

# 十六分音型（音級位移），用於快速練習曲的「音型模進」
FIGS = [[0, 1, 2, 3], [0, -1, -2, -3], [0, 1, 0, -1], [0, -1, 0, 1], [0, 2, 1, 3], [0, -2, -1, -3],
        [0, 1, 2, 1], [0, -1, -2, -1], [0, 2, 4, 2], [0, 0, 1, 1], [0, 0, -1, -1], [0, 4, 2, 0]]

TECH_ZH = {'slur': '連弓', 'det': '分弓', 'stac': '頓弓', 'acc': '重音', 'tr': '顫音', 'gr': '倚音',
           'mo': '波音', 'trip': '三連音', 'sext': '六連音', 'syn': '切分節奏', 'chrom': '變化音',
           'shift': '換把', 'mix': '變換拍子', 'dyn': '力度對比', 'fast': '快速十六分音符',
           'slow': '慢板長弓與音色', 'tie': '延音線', 'rest': '休止與起弓'}


def ksig(key, mode):
    tonic_pc = TONIC[key] % 12
    rel_major_pc = (tonic_pc - [0, 3, 2, 7][['maj', 'min', 'dor', 'mix'].index(mode)] * 0) % 12
    # 找出與此調式同音組的大調
    shift = {'maj': 0, 'min': 3, 'dor': -2, 'mix': 5}[mode]
    pc = (tonic_pc + shift) % 12
    table = {0: 0, 7: 1, 2: 2, 9: 3, 4: 4, 11: 5, 5: -1, 10: -2, 3: -3, 8: -4}
    return table[pc]


class Composer:
    def __init__(self, prof):
        self.p = prof
        self.rng = random.Random(1000 + prof['src'] * 7919)
        self.scale = SCALES[prof['mode']]
        self.base = TONIC[prof['key']]
        if self.base > 64:  # 讓主音的「0 級」落在 D4 附近，往下仍可用到 D4
            self.base -= 12
        self.lo_i = self.idx_at_least(LOW)
        self.hi_i = self.idx_at_most(prof['hi'])

    # ---- 音級 <-> MIDI ----
    def midi(self, i):
        return self.base + 12 * (i // 7) + self.scale[i % 7]

    def idx_at_least(self, m):
        i = -14
        while self.midi(i) < m:
            i += 1
        return i

    def idx_at_most(self, m):
        i = 40
        while self.midi(i) > m:
            i -= 1
        return i

    def clamp(self, i):
        while i < self.lo_i or i > self.hi_i:
            if i < self.lo_i:
                i = 2 * self.lo_i - i
            if i > self.hi_i:
                i = 2 * self.hi_i - i
        return i

    def tonic_near(self, i, deg=0):
        c = [k for k in range(self.lo_i, self.hi_i + 1) if k % 7 == deg]
        return min(c, key=lambda k: abs(k - i))

    def wchoice(self, d):
        ks = list(d)
        return self.rng.choices(ks, [d[k] for k in ks])[0]

    # ---- 節奏 ----
    def meters(self):
        p, t = self.p, self.p['time']
        if isinstance(t, list):
            if p['src'] == 34:
                return [t[b % len(t)] for b in range(p['bars'] - 1)] + ['3/4']
            return [t[b % len(t)] for b in range(p['bars'])]
        return [t] * p['bars']

    def bar_rhythm(self, sig, cadence=False, final=False):
        g = SIG[sig]
        rhy = self.p['rhy']
        out = []
        compound = g[0] == F(3, 2)
        mixed = len(set(g)) > 1  # 5/8、7/8：單拍與附點拍混合
        if final:
            tot = sum(g)
            if mixed:
                return list(g)
            if tot > 4:
                return [F(3, 2)] * (len(g) - 2) + [3]
            fast = self.p['tempo'] >= 100 and not compound and tot <= 2
            if fast:
                return [F(1, 2), -F(1, 2)] + [-1] * (int(tot) - 1)
            return [tot] if tot <= 4 else [tot]
        if cadence:
            tot = sum(g)
            if mixed:
                return [F(1, 2), F(1, 2)] + list(g[1:])
            if compound:
                return [F(1, 2), F(1, 2), F(1, 2)] + [F(3, 2)] * (len(g) - 1) if len(g) > 1 else [F(3, 2)]
            if tot == 4:
                return self.rng.choice([[1, 1, 2], [F(1, 2), F(1, 2), 1, 2], [2, 2], [F(3, 2), F(1, 2), 2], [1, 3]])
            if tot == 3:
                return self.rng.choice([[1, 2], [F(1, 2), F(1, 2), 2], [3]])
            return self.rng.choice([[F(1, 2), F(1, 2), 1], [2], [F(1, 4), F(1, 4), F(1, 2), 1]])
        k = 0
        while k < len(g):
            beat = g[k]
            if beat == F(3, 2):
                opts = {c: w for c, w in rhy.items() if c.startswith('c_')} or {'c_eee': 2, 'c_qe': 1}
                out += CELLS[self.wchoice(opts)]
                k += 1
                continue
            rest = 0
            while k + rest < len(g) and g[k + rest] == 1:
                rest += 1
            opts = {}
            for c, w in rhy.items():
                if c.startswith('c_'):
                    continue
                L = sum(abs(x) for x in CELLS[c])
                if L <= rest and (L == 1 or k % 2 == 0 or L == 3):
                    if L == 3 and k != 0:
                        continue
                    opts[c] = w
            c = self.wchoice(opts) if opts else 'q'
            out += CELLS[c]
            k += int(sum(abs(x) for x in CELLS[c]))
        return out

    # ---- 音高 ----
    def walk(self, start, durs, target_fn, leap):
        """依目標輪廓的隨機級進；大跳後反向級進。"""
        res, cur, last_step = [], start, 0
        n = len(durs)
        for j, d in enumerate(durs):
            if d < 0:
                res.append(None)
                continue
            if not res or all(r is None for r in res):
                res.append(cur)
                continue
            tgt = target_fn(j / max(1, n - 1))
            cand = {}
            for s in range(-5, 6):
                w = {0: 0.35, 1: 3, 2: 1.4, 3: 0.7 * leap * 4, 4: 0.5 * leap * 4, 5: 0.3 * leap * 4}[abs(s)]
                if abs(d) <= F(1, 4) and abs(s) >= 3:
                    w *= 0.4
                if abs(last_step) >= 3 and (s * last_step > 0 or abs(s) > 1):
                    w *= 0.15
                w *= math.exp(-abs(cur + s - tgt) * 0.45)
                ni = cur + s
                if ni < self.lo_i or ni > self.hi_i:
                    continue
                cand[s] = w
            s = self.wchoice(cand)
            cur += s
            last_step = s if s else last_step
            res.append(cur)
        return res

    def figuration(self, start, n_beats, target):
        fig = self.rng.choice(FIGS)
        span = max(fig) - min(fig)
        step = 1 if target > start else -1
        if abs(target - start) > 6:
            step *= 2
        res, cur = [], start
        for b in range(n_beats):
            for o in fig:
                res.append(self.clamp(cur + o))
            cur = self.clamp(cur + step)
            if (step > 0 and cur + max(fig) > self.hi_i) or (step < 0 and cur + min(fig) < self.lo_i):
                step = -step
        return res

    # ---- 主流程 ----
    def compose(self):
        p, rng = self.p, self.rng
        meters = self.meters()
        nb = len(meters)
        beats_per = sum(SIG[meters[0]])
        plen = 8 if beats_per <= F(3, 2) or (beats_per == 2 and p['tempo'] >= 100) else 4
        if beats_per == 2 and p['tempo'] < 100:
            plen = 4
        phrases = []
        b = 0
        while b < nb:
            L = plen if nb - b >= plen + 2 or nb - b == plen else nb - b
            if nb - b - L < plen // 2 and nb - b - L > 0:
                L = nb - b
            phrases.append((b, L))
            b += L
        n_ph = len(phrases)
        # 段落：A A' B B' ... A''（最後一句回到主題）
        labels = []
        for k in range(n_ph):
            if k == n_ph - 1:
                labels.append('Af')
            elif k == 0:
                labels.append('A')
            elif k == 1:
                labels.append("A'")
            elif k % 2 == 0:
                labels.append('B')
            else:
                labels.append("B'")
        dyns = p.get('dyn', ['mf'])
        base_dyn = dyns[0]

        def dyn_for(lab, k):
            if lab == 'A':
                return base_dyn
            if lab == "A'":
                return base_dyn if len(dyns) < 2 or rng.random() < .5 else dyns[1]
            if lab in ('B', "B'"):
                others = [d for d in dyns if d != base_dyn] or [base_dyn]
                return others[(k // 2) % len(others)]
            return base_dyn if 'f' not in dyns or rng.random() < .5 else 'f'

        notes = []  # dict(m, d, bar, a(set), g, v)
        motif = None  # A 段前兩小節（節奏＋音級）
        hi_center = (self.lo_i + self.hi_i) // 2
        cur = self.tonic_near(self.lo_i + 4, rng.choice([0, 2, 4]))
        tie_p = p.get('tie', 0)
        for k, (b0, L) in enumerate(phrases):
            lab = labels[k]
            final = lab == 'Af'
            ph_notes = []
            reg = hi_center + (3 if lab.startswith('B') else 0) + rng.choice([-1, 0, 1])
            reg = min(reg, self.hi_i - 2)
            cad_deg = 0 if lab in ("A'", 'Af') else rng.choice([4, 4, 1]) if lab == 'A' else rng.choice([4, 5, 1])
            seq_dir = rng.choice([-1, 1])
            seq_src = None
            for j in range(L):
                bar = b0 + j
                sig = meters[bar]
                is_last_bar = j == L - 1
                if is_last_bar:
                    durs = self.bar_rhythm(sig, cadence=not (final and bar == nb - 1), final=(final and bar == nb - 1))
                elif lab in ("A'", 'Af') and motif and j < 2 and j < len(motif) and motif[j][2] == sig and rng.random() < .8:
                    durs = list(motif[j][0])
                elif j == 2 and ph_notes and ph_notes[0][2] == sig and rng.random() < .55:
                    durs = list(ph_notes[0][0])
                else:
                    durs = self.bar_rhythm(sig)
                nn = len(durs)
                # 音高
                if is_last_bar:
                    tgt = self.tonic_near(cur, cad_deg)
                    pits = []
                    sounding = [d for d in durs if d > 0]
                    approach = len(sounding) - 1
                    # 從目前位置依輪廓接近終止音，最後一個接近音必為終止音的上／下鄰音
                    app_d = [d for d in durs if d > 0][:approach]
                    path = []
                    if approach:
                        c0 = cur
                        path = [x for x in self.walk(c0, app_d, lambda x, c0=c0, tg=tgt: c0 + (tg - c0) * x, .1) if x is not None]
                        nb_ = tgt + (1 if path[-1] >= tgt else -1)
                        if nb_ > self.hi_i or nb_ < self.lo_i:
                            nb_ = 2 * tgt - nb_
                        if abs(path[-1] - tgt) != 1:
                            path[-1] = nb_
                        if len(path) >= 2 and path[-2] == path[-1]:
                            path[-2] = self.clamp(path[-1] + (1 if path[-1] > tgt else -1))
                    path.append(tgt)
                    it = iter(path)
                    pits = [next(it) if d > 0 else None for d in durs]
                elif lab in ("A'", 'Af') and motif and j < 2 and j < len(motif) and durs == motif[j][0]:
                    pits = list(motif[j][1])
                elif lab.startswith('B') and j in (1, 2) and seq_src and durs == seq_src[0]:
                    sh = seq_dir * j
                    pits = [None if x is None else self.clamp(x + sh) for x in seq_src[1]]
                else:
                    use_fig = p.get('fig', 0) and len(durs) % 4 == 0 and all(abs(d) == F(1, 4) for d in durs) and rng.random() < p['fig'] * 1.4
                    peak_pos = .6 if lab.startswith('B') else .5
                    a0 = cur

                    def tf(x, a0=a0, j=j, L=L):
                        pos = (j + x) / L
                        if pos < peak_pos:
                            return a0 + (reg + 2 - a0) * pos / peak_pos
                        return reg + 2 - (reg + 2 - self.tonic_near(reg, cad_deg)) * (pos - peak_pos) / (1 - peak_pos)
                    if use_fig:
                        pits = self.figuration(cur, len(durs) // 4, int(round(tf(1))))
                    else:
                        pits = self.walk(cur, durs, tf, p.get('leap', .2))
                if lab.startswith('B') and j == 0:
                    seq_src = (durs, pits)
                ph_notes.append((durs, pits, sig))
                for d, i in zip(durs, pits):
                    if d < 0:
                        notes.append({'r': 1, 'd': -d, 'bar': bar, 'a': set()})
                    else:
                        notes.append({'i': i, 'm': self.midi(i), 'd': d, 'bar': bar, 'a': set(), 'ph': k})
                        cur = i
            if lab == 'A':
                motif = ph_notes[:2]
            # 句末記號
            for n in reversed(notes):
                if not n.get('r'):
                    n['a'].add('end')
                    break
        self.notes = notes
        self.meters_ = meters
        self.phrases = phrases
        self.labels = labels
        self.post_ties()
        self.post_chrom()
        self.post_artic()
        self.post_dyn(dyn_for)
        return self

    def post_ties(self):
        tie_p = self.p.get('tie', 0)
        N = self.notes
        for k in range(1, len(N)):
            a, b = N[k - 1], N[k]
            if a.get('r') or b.get('r') or 'end' in a['a'] or b['bar'] == a['bar']:
                continue
            if a['d'] >= F(1, 2) and self.rng.random() < tie_p and b['bar'] < len(self.meters_) - 1:
                b['m'], b['i'] = a['m'], a['i']
                b['tie'] = 1

    def post_chrom(self):
        cp = self.p.get('chrom', 0)
        N = self.notes
        sc = {(self.base + x) % 12 for x in self.scale}
        minor = self.p['mode'] == 'min'
        for k in range(len(N) - 1):
            a, b = N[k], N[k + 1]
            if a.get('r') or b.get('r') or a.get('tie') or b.get('tie'):
                continue
            # 小調：往主音的導音升高
            if minor and b['m'] % 12 == self.base % 12 and b['m'] - a['m'] == 2:
                a['m'] += 1
                continue
            if not cp or a['d'] > F(1, 2) or self.rng.random() >= cp:
                continue
            if b['m'] - a['m'] == 2 and (a['m'] + 1) % 12 not in sc:
                a['m'] += 1  # 升高經過音／導向音
            elif a['m'] - b['m'] == 2 and (a['m'] - 1) % 12 not in sc and self.rng.random() < .4:
                a['m'] -= 1
        # 延音線兩端保持同音
        for k in range(1, len(N)):
            if N[k].get('tie'):
                N[k]['m'] = N[k - 1]['m']

    def post_artic(self):
        p, rng, N = self.p, self.rng, self.notes
        sl, st, ac = p.get('slur', 0), p.get('stac', 0), p.get('acc', 0)
        tr, gr, mo = p.get('tr', 0), p.get('gr', 0), p.get('mo', 0)
        # 依小節、拍分組
        t = F(0)
        bar_st, acc_t = [], F(0)
        for s in self.meters_:
            bar_st.append(acc_t)
            acc_t += sum(SIG[s])
        for n in N:
            n['t'] = t
            t += n['d']
        groups = {}
        for idx, n in enumerate(N):
            bs = bar_st[n['bar']]
            g = SIG[self.meters_[n['bar']]]
            pos, gi, q = n['t'] - bs, 0, F(0)
            for gi, gl in enumerate(g):
                if pos < q + gl:
                    break
                q += gl
            groups.setdefault((n['bar'], gi), []).append(idx)
        stac_bars = {b for b in range(len(self.meters_)) if rng.random() < st * 2.2}
        slow = p['tempo'] <= 66
        keys = sorted(groups)
        gi = 0
        while gi < len(keys):
            ids = [i for i in groups[keys[gi]] if not N[i].get('r')]
            span = ids
            # 慢板：把相鄰兩拍連成一弓
            if slow and gi + 1 < len(keys) and keys[gi + 1][0] == keys[gi][0] and rng.random() < .5:
                nxt = [i for i in groups[keys[gi + 1]] if not N[i].get('r')]
                if nxt and len(ids) + len(nxt) <= 8 and not any(N[i].get('r') for i in range(ids[0], nxt[-1] + 1) if ids):
                    span = ids + nxt
                    gi += 1
            gi += 1
            if len(span) < 2 or any(N[i].get('r') for i in range(span[0], span[-1] + 1)):
                continue
            r = rng.random()
            if r < sl:
                if len(span) >= 4 and rng.random() < .35:
                    a, b = span[0], span[1]  # 兩連兩分
                    N[a]['a'].add('('); N[b]['a'].add(')')
                    if len(span) >= 4:
                        N[span[2]]['a'].add('('); N[span[3]]['a'].add(')')
                else:
                    N[span[0]]['a'].add('('); N[span[-1]]['a'].add(')')
                for i in span:
                    N[i]['sl'] = 1
            elif N[span[0]]['bar'] in stac_bars:
                for i in span:
                    if N[i]['d'] <= F(1, 2) and not N[i].get('tie'):
                        N[i]['a'].add('.')
        # 重音、顫音、倚音、波音
        dyn_hi = set()
        for k, n in enumerate(N):
            if n.get('r') or n.get('tie'):
                continue
            on_beat = n['t'] == bar_st[n['bar']]
            if ac and (on_beat and rng.random() < ac * 1.6 or (n['d'] >= F(1, 2) and rng.random() < ac * .4)):
                if '.' not in n['a'] or rng.random() < .5:
                    n['a'].add('>')
            long_ = n['d'] >= F(1, 2) and 'end' not in n['a']
            if tr and long_ and k > 0 and rng.random() < tr * 2.2:
                n['a'].add('tr')
            elif mo and long_ and rng.random() < mo * 2.2:
                n['a'].add('mo')
            elif gr and n['d'] >= F(1, 2) and k > 0 and not N[k - 1].get('r') and rng.random() < gr * 2.5:
                gi_ = self.clamp(n['i'] + rng.choice([1, 1, 2, -1]))
                if self.midi(gi_) != n['m']:
                    n['g'] = self.midi(gi_)
        # 拍點對齊的三連音標記
        for k, n in enumerate(N):
            if n['d'].denominator % 3 == 0:
                n['a'].add('3')

    def post_dyn(self, dyn_for):
        N, rng = self.notes, self.rng
        marks, hps = [], []
        prev = None
        for k, (b0, L) in enumerate(self.phrases):
            ids = [i for i, n in enumerate(N) if n.get('ph') == k]
            if not ids:
                continue
            d = dyn_for(self.labels[k], k)
            base = VEL[d]
            if d != prev:
                marks.append((ids[0], d))
            prev = d
            pk = max(ids[len(ids) // 4:] or ids, key=lambda i: N[i]['m'])
            shape = rng.random()
            for i in ids:
                N[i]['v'] = base
            if shape < .75 and pk != ids[0] and pk != ids[-1]:
                up = min(base + 16, 118)
                for i in ids:
                    if i <= pk:
                        x = (i - ids[0]) / max(1, pk - ids[0])
                        N[i]['v'] = base + (up - base) * x
                    else:
                        x = (i - pk) / max(1, ids[-1] - pk)
                        N[i]['v'] = up + (base - 6 - up) * x
                hps.append((ids[0], pk, '<'))
                hps.append((pk, ids[-1], '>'))
            elif shape < .9:
                for i in ids:
                    x = (i - ids[0]) / max(1, ids[-1] - ids[0])
                    N[i]['v'] = base + 12 * x
                hps.append((ids[0], ids[-1], '<'))
        # 休止符、重音
        for n in N:
            if n.get('r'):
                n['v'] = 0
            elif '>' in n['a']:
                n['v'] = min(124, n['v'] + 14)
            n['v'] = int(round(n['v']))
        self.marks, self.hps = marks, hps

    # ---- 特徵與難度 ----
    def analyse(self):
        p, N = self.p, self.notes
        S = [n for n in N if not n.get('r')]
        tot = sum(n['d'] for n in N)
        nps = len(S) / float(tot) * p['tempo'] / 60
        shortest = min(n['d'] for n in S)
        tech = set()
        A = lambda x: sum(1 for n in S if x in n['a'])
        if any(n.get('sl') for n in S):
            tech.add('slur')
        if A('.'):
            tech.add('stac')
        if A('>'):
            tech.add('acc')
        if A('tr'):
            tech.add('tr')
        if A('mo'):
            tech.add('mo')
        if any('g' in n for n in S):
            tech.add('gr')
        if any(n['d'] == F(1, 3) for n in S):
            tech.add('trip')
        if any(n['d'] == F(1, 6) for n in S):
            tech.add('sext')
        if any(n.get('tie') for n in S):
            tech.add('tie')
        sc = {(self.base + x) % 12 for x in self.scale}
        chrom = sum(1 for n in S if n['m'] % 12 not in sc)
        if chrom:
            tech.add('chrom')
        hi = max(n['m'] for n in S)
        if hi >= 83:
            tech.add('shift')
        if isinstance(p['time'], list) or p['time'] in ('5/8', '7/8'):
            tech.add('mix')
        if len({m[1] for m in self.marks}) >= 3:
            tech.add('dyn')
        if shortest <= F(1, 4) and nps >= 5:
            tech.add('fast')
        if p['tempo'] <= 60 and not (isinstance(p['time'], str) and p['time'].endswith('/8')):
            tech.add('slow')
        if any(n.get('r') for n in N):
            tech.add('rest')
        if not tech & {'slur'} or sum(1 for n in S if not n.get('sl')) > len(S) * .5:
            tech.add('det')
        score = (nps * 0.9 + (hi - 79) * 0.35 + chrom / len(S) * 30 + 1.2 * len(tech & {'tr', 'mo', 'gr'})
                 + 0.8 * len(tech & {'trip', 'sext', 'mix', 'chrom'}) + (0.9 if 'slow' in tech else 0)
                 + 0.25 * len(tech)
                 # 複拍子的切分感與二胡上較難的調（指法把位不順手）另加難度
                 + (1.5 if p['time'] in ('3/8', '6/8', '12/8') else 0)
                 + {'Bb': 1.0, 'Eb': 1.4, 'E': 1.2, 'A': 0.6}.get(p['key'], 0))
        self.meta = {'nps': round(nps, 2), 'hi': hi, 'chrom': chrom, 'tech': sorted(tech), 'score': round(score, 2)}
        return self.meta


# ---------------- MIDI ----------------
def vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.insert(0, (n & 0x7F) | 0x80)
        n >>= 7
    return bytes(out)


def track(events):
    events.sort(key=lambda e: (e[0], e[1]))
    data, last = b'', 0
    for t, _, raw in events:
        data += vlq(t - last) + raw
        last = t
    data += b'\x00\xff\x2f\x00'
    return b'MTrk' + struct.pack('>I', len(data)) + data


def meta(tp, txt):
    b = txt.encode('utf-8') if isinstance(txt, str) else txt
    return b'\xff' + bytes([tp]) + vlq(len(b)) + b


def write_midi(path, c, title, num, label=None):
    TPQ = 480
    N, p = c.notes, c.p
    T = lambda q: int(round(q * TPQ))
    t0 = [(0, 0, meta(3, title)), (0, 0, meta(2, '© ' + BRAND)),
          (0, 0, meta(1, label or f'{BRAND} 練習曲 第{num}首 / Meister Erhu Etude {num}'))]
    ks = ksig(p['key'], p['mode'])
    t0.append((0, 1, b'\xff\x59\x02' + struct.pack('b', ks) + bytes([1 if p['mode'] == 'min' else 0])))
    bar_t, q = [], F(0)
    prev_sig = None
    for b, s in enumerate(c.meters_):
        bar_t.append(q)
        if s != prev_sig:
            nn, dd = map(int, s.split('/'))
            t0.append((T(q), 1, b'\xff\x58\x04' + bytes([nn, int(math.log2(dd)), 24, 8])))
            prev_sig = s
        q += sum(SIG[s])
    end_q = q
    tempo = p['tempo']
    us = lambda bpm: struct.pack('>I', int(60_000_000 / bpm))[1:]
    t0.append((0, 2, b'\xff\x51\x03' + us(tempo)))
    if p.get('rit'):
        rs = bar_t[-2] if len(bar_t) >= 2 else 0
        steps = 8
        for k in range(1, steps + 1):
            qq = rs + (end_q - rs) * F(k - 1, steps)
            t0.append((T(qq), 2, b'\xff\x51\x03' + us(tempo * (1 - 0.28 * k / steps))))
    for i, d in c.marks:
        t0.append((T(N[i]['t']), 3, meta(6, d)))
    ev = [(0, 0, meta(3, '二胡 Erhu')), (0, 1, bytes([0xC0, 110])), (0, 2, bytes([0xB0, 7, 108])),
          (0, 3, bytes([0xB0, 11, 100]))]
    expr = lambda v: max(40, min(127, int(54 + (v - 36) * 0.95)))
    for k, n in enumerate(N):
        if n.get('r') or n.get('tie'):
            continue
        L = n['d']
        j = k + 1
        while j < len(N) and N[j].get('tie'):
            L += N[j]['d']
            j += 1
        st, du = T(n['t']), T(L)
        v = n['v']
        art = n['a']
        gate = du if n.get('sl') and ')' not in art else int(du * (0.5 if '.' in art else 0.92))
        # 表情控制（漸強漸弱）：在音頭設定，長音內再補一次
        ev.append((st, 4, bytes([0xB0, 11, expr(v)])))
        ev.append((st, 4, bytes([0xB0, 1, 50 if L >= 1 else 15])))
        vel = max(1, min(127, int(v + (8 if '>' in art else 0))))
        m = n['m']

        def note(s, dur, pitch, vv):
            ev.append((s, 6, bytes([0x90, pitch, vv])))
            ev.append((s + max(10, dur), 5, bytes([0x80, pitch, 0])))
        if 'g' in n:
            gl = min(T(F(1, 8)), du // 3)
            note(st, gl, n['g'], max(1, vel - 10))
            st += gl
            du -= gl
            gate = max(30, gate - gl)
        if 'tr' in art:
            up = c.midi(c.clamp(c.idx_at_least(m) + 1)) if m in [c.midi(x) for x in range(c.lo_i, c.hi_i + 2)] else m + 2
            up = m + 2 if up <= m else up
            seg = max(40, int(TPQ * p['tempo'] / 60 / 14))
            s, alt = st, 0
            while s + seg < st + gate:
                note(s, seg, m if alt % 2 == 0 else up, vel if alt == 0 else max(1, vel - 12))
                s += seg
                alt += 1
            note(s, max(30, st + gate - s), m, vel - 6)
        elif 'mo' in art:
            up = m + 2
            sg = min(T(F(1, 16)), gate // 4)
            note(st, sg, m, vel); note(st + sg, sg, up, vel - 10); note(st + 2 * sg, gate - 2 * sg, m, vel - 4)
        else:
            note(st, gate, m, vel)
    with open(path, 'wb') as f:
        f.write(b'MThd' + struct.pack('>IHHH', 6, 1, 2, TPQ) + track(t0) + track(ev))


# ---------------- 輸出 ----------------
def fnum(x):
    return round(float(x), 6) if F(x).denominator not in (3, 6, 12) else [F(x).numerator, F(x).denominator]


FOCUS_ORDER = ['fast', 'slow', 'slur', 'det', 'stac', 'acc', 'tr', 'mo', 'gr', 'trip', 'sext',
               'syn', 'chrom', 'shift', 'mix', 'dyn', 'tie', 'rest']


def entry(c, num, lv, title, eid, midi_rel):
    """把一首作品轉成 App 用的資料。"""
    p = c.p
    tech = c.meta['tech']
    notes = []
    for n in c.notes:
        if n.get('r'):
            notes.append([0, fnum(n['d']), 0, 'r'])
            continue
        a = ''.join(sorted(n['a'] - {'end'}, key=lambda s: '(.>tmo3)'.find(s[0])))
        a = a.replace('tr', 't').replace('mo', 'w')
        if n.get('tie'):
            a += '~'
        row = [n['m'], fnum(n['d']), n['v'], a]
        if 'g' in n:
            row.append(n['g'])
        notes.append(row)
    return {
        'id': eid, 'no': num, 'lv': lv, 'src': p['src'], 'title': title,
        'key': p['key'], 'mode': p['mode'], 'ks': ksig(p['key'], p['mode']), 'tonic': TONIC[p['key']] % 12,
        'keyName': f"{p['key']} {MODE_ZH[p['mode']]}",
        'time': p['time'] if isinstance(p['time'], str) else 'mix', 'meters': c.meters_,
        'tempo': p['tempo'], 'tempoMark': p.get('tempo_mark', f"♩={p['tempo']}"), 'rit': p.get('rit', 0),
        'tech': tech, 'focus': '、'.join(TECH_ZH[x] for x in FOCUS_ORDER if x in tech),
        'score': c.meta['score'], 'nps': c.meta['nps'], 'hi': c.meta['hi'],
        'midi': midi_rel, 'marks': [[i, d] for i, d in c.marks],
        'hp': [[a, b, s] for a, b, s in c.hps], 'notes': notes,
    }


def main():
    src = json.load(open(os.path.join(HERE, 'source_profiles.json'), encoding='utf-8'))
    comps = []
    for prof in src['profiles']:
        c = Composer(prof).compose()
        c.analyse()
        comps.append(c)
    # 依難度排序（同分維持原教材順序）
    comps.sort(key=lambda c: (round(c.meta['score'] * 2) / 2, c.p['src']))
    out = []
    for k, c in enumerate(comps):
        num = k + 1
        lv = min(6, 1 + int(k * 6 / len(comps)))
        p = c.p
        title = f'美斯特練習曲 第{num}首'
        mid = f'mst_{num:03d}.mid'
        write_midi(os.path.join(HERE, 'midi', mid), c, title, num)
        e = entry(c, num, lv, title, f"m{p['src']:03d}", 'etudes/midi/' + mid)
        out.append(e)
        print(f"#{num:3d} lv{lv} src{p['src']:3d} {p['key']}{p['mode']:3s} {str(p['time'])[:8]:8s} ♩{p['tempo']:3d} "
              f"bars{len(c.meters_):3d} notes{len(e['notes']):4d} nps{c.meta['nps']:5.2f} hi{c.meta['hi']} score{c.meta['score']:6.2f} {e['focus']}")
    json.dump({'brand': BRAND, 'version': 1, 'count': len(out), 'etudes': out},
              open(os.path.join(HERE, 'etudes.json'), 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))


if __name__ == '__main__':
    main()
