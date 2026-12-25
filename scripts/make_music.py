"""Generates the FII/DII Short's background music: 8 tracks in clearly different genres
(not just different chords), all synthesized here -- royalty-free, no samples.

    .venv/Scripts/python scripts/make_music.py

Writes reels/fii_dii/assets/audio/music_<i>.wav (24s each) + music.wav (= music_0).
Index -> genre is listed in GENRES; tasks/fii_dii_style.py maps them to buy/sell days.
Each genre has its own instruments, tempo, groove and mix, so consecutive days sound different.
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_audio  # noqa: E402  (reuses its corporate-motivational generator for track 0)

SR = 44100
DUR = 24.0
N = int(SR * DUR)
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "reels" / "fii_dii" / "assets" / "audio"
GENRES = ["corporate", "edm", "synthwave", "indian", "cinematic", "trap", "lofi", "piano"]


def hz(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def tt(sec):
    return np.arange(int(SR * sec)) / SR


def put(buf, start, sig, gain=1.0):
    i = int(start * SR)
    if i >= len(buf) or i < 0:
        return
    j = min(len(buf), i + len(sig))
    buf[i:j] += sig[: j - i] * gain


def lp(x, fc, order=2):
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    return np.fft.irfft(X / np.sqrt(1 + (f / fc) ** (2 * order)), len(x))


def hp(x, fc, order=2):
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR) + 1e-9
    return np.fft.irfft(X / np.sqrt(1 + (fc / f) ** (2 * order)), len(x))


def reverb(x, rng, seconds=1.8, bright=6000):
    ir = rng.standard_normal(int(SR * seconds)) * np.exp(-np.arange(int(SR * seconds)) / (SR * seconds / 6))
    ir = lp(ir, bright)
    ir[: int(SR * 0.012)] = 0
    n = len(x) + len(ir)
    size = 1 << (n - 1).bit_length()
    y = np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(ir, size), size)[: len(x)]
    return y / (np.max(np.abs(y)) + 1e-9) * (np.max(np.abs(x)) + 1e-9)


# ---------------- instruments ----------------
def saw(f, t, maxh=None):
    h = maxh or max(1, min(40, int(14000 / f)))
    return sum(np.sin(2 * np.pi * f * k * t) / k for k in range(1, h + 1))


def square(f, t):
    return sum(np.sin(2 * np.pi * f * k * t) / k for k in range(1, max(2, min(30, int(12000 / f))), 2))


def env(t, a=0.005, d=0.3, s=0.0, length=None, r=0.08):
    e = np.minimum(1, t / max(a, 1e-4))
    dec = s + (1 - s) * np.exp(-np.maximum(0, t - a) / max(d, 1e-4))
    e = e * dec
    if length is not None:
        e = e * np.clip((length + r - t) / r, 0, 1)
    return e


def kick(punch=1.0, dec=0.35):
    t = tt(0.6)
    f = 45 + 110 * punch * np.exp(-t / 0.035)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / dec)


def snare(rng, tone=190, dec=0.16, noise=1.0):
    t = tt(0.45)
    n = hp(rng.standard_normal(t.size), 1500) * np.exp(-t / dec) * noise
    return n + 0.5 * np.sin(2 * np.pi * tone * t) * np.exp(-t / 0.07)


def hat(rng, dec=0.03, open_=False):
    t = tt(0.4 if open_ else 0.08)
    return hp(rng.standard_normal(t.size), 7500) * np.exp(-t / (0.16 if open_ else dec))


def clap(rng):
    t = tt(0.3)
    n = hp(lp(rng.standard_normal(t.size), 4000), 900)
    e = np.zeros_like(t)
    for off in (0, 0.011, 0.022):
        e += (t >= off) * np.exp(-np.maximum(0, t - off) / 0.012)
    return n * (e + 0.6 * np.exp(-t / 0.12))


def tom(f, dec=0.5):
    t = tt(1.2)
    fr = f * (1 + 0.6 * np.exp(-t / 0.05))
    return np.sin(2 * np.pi * np.cumsum(fr) / SR) * np.exp(-t / dec)


def bass808(f, length):
    t = tt(length + 0.1)
    fr = f * (1 + 1.2 * np.exp(-t / 0.03))
    s = np.sin(2 * np.pi * np.cumsum(fr) / SR) * env(t, 0.003, 1.2, 0.0, length, 0.06)
    return np.tanh(2.2 * s)


def fm_bell(f, length, idx=3.0, ratio=3.5, dec=0.9):
    t = tt(length + 0.6)
    i = idx * np.exp(-t / 0.4)
    return np.sin(2 * np.pi * f * t + i * np.sin(2 * np.pi * f * ratio * t)) * env(t, 0.002, dec)


def rhodes(f, length):
    t = tt(length + 0.5)
    i = 1.2 * np.exp(-t / 0.5)
    tone = np.sin(2 * np.pi * f * t + i * np.sin(2 * np.pi * f * t)) + 0.25 * np.sin(2 * np.pi * 2 * f * t) * np.exp(-t / 0.3)
    return tone * env(t, 0.004, 1.6, 0.2, length, 0.3) * (1 + 0.15 * np.sin(2 * np.pi * 4.5 * t))


def piano(f, length):
    t = tt(length + 1.5)
    out = np.zeros_like(t)
    for k in range(1, 9):
        fk = f * k * np.sqrt(1 + 0.0004 * k * k)
        if fk > 16000:
            break
        out += np.sin(2 * np.pi * fk * t) / k ** 1.3 * np.exp(-t * (0.9 + 0.7 * k))
    return out * np.minimum(1, t / 0.003) * np.clip((length + 1.2 - t) / 1.2, 0, 1)


def pluck_ks(f, length, rng, decay=0.996, buzz=0.0):
    """Karplus-Strong string, vectorised one period at a time (sitar-ish with buzz > 0)."""
    p = max(2, int(SR / f))
    total = int(SR * (length + 0.4))
    y = np.zeros(total + p)
    y[:p] = rng.uniform(-1, 1, p)
    for k in range(1, (total // p) + 1):
        prev = y[(k - 1) * p: k * p]
        nxt = decay * 0.5 * (prev + np.roll(prev, 1))
        y[k * p: (k + 1) * p] = nxt[: len(y[k * p: (k + 1) * p])]
    y = y[:total]
    if buzz:
        y = np.tanh(y * (1 + 6 * buzz)) + buzz * 0.3 * hp(y, 3000)
    return y


def pad(freqs, length, cutoff=1800, attack=0.6, detune=0.004):
    t = tt(length + 0.8)
    out = np.zeros_like(t)
    for f in freqs:
        for d in (-detune, 0, detune):
            out += saw(f * (1 + d), t, 12)
    out = lp(out, cutoff)
    return out * env(t, attack, 10, 1.0, length, 0.7)


def supersaw(f, length):
    t = tt(length + 0.1)
    out = sum(saw(f * (1 + d), t, 24) for d in (-0.012, -0.005, 0, 0.005, 0.012))
    return out * env(t, 0.004, 0.18, 0.25, length, 0.05)


def tabla(kind, rng):
    t = tt(0.7)
    if kind in ("dha", "ge", "dhi"):
        fr = 85 * (1 + 0.35 * np.minimum(1, t / 0.12))
        low = np.sin(2 * np.pi * np.cumsum(fr) / SR) * np.exp(-t / 0.35)
    else:
        low = 0
    if kind in ("dha", "na", "ti", "dhi"):
        f0 = 540 if kind != "ti" else 720
        high = (np.sin(2 * np.pi * f0 * t) + 0.5 * np.sin(2 * np.pi * f0 * 2.02 * t)) * np.exp(-t / (0.22 if kind != "ti" else 0.08))
        high = high + 0.3 * hp(rng.standard_normal(t.size), 3000) * np.exp(-t / 0.01)
    else:
        high = 0
    if kind == "ka":
        return hp(rng.standard_normal(t.size), 1200) * np.exp(-t / 0.03)
    return low + 0.6 * high


def sidechain(n_samples, beats, depth=0.6, rel=0.14):
    d = np.ones(n_samples)
    for b in beats:
        i = int(b * SR)
        if i >= n_samples:
            continue
        seg = np.arange(min(n_samples - i, int(SR * 0.5))) / SR
        d[i: i + len(seg)] = np.minimum(d[i: i + len(seg)], 1 - depth * np.exp(-seg / rel))
    return d


def finish(stems, rng, rev_send=0.25, rev_len=1.8, master_lp=None, width=0.004):
    """stems: list of (signal, gain, reverb_amount)."""
    dry = np.zeros(N)
    wet_in = np.zeros(N)
    for sig, g, r in stems:
        s = np.asarray(sig)[:N]
        if len(s) < N:
            s = np.pad(s, (0, N - len(s)))
        s = s / (np.max(np.abs(s)) + 1e-9) * g
        dry += s
        wet_in += s * r
    wl = reverb(wet_in, rng, rev_len)
    wr = reverb(wet_in, rng, rev_len)
    d = int(SR * width)
    left = dry + rev_send * wl
    right = np.concatenate([np.zeros(d), dry[:-d]]) * 0.15 + dry * 0.85 + rev_send * wr
    if master_lp:
        left, right = lp(left, master_lp), lp(right, master_lp)
    t = np.arange(N) / SR
    fade = np.minimum(1, np.minimum(t / 0.3, (DUR - t) / 1.5))
    left, right = np.tanh(left * fade * 1.2), np.tanh(right * fade * 1.2)
    return left, right


# ---------------- genres ----------------
def g_edm(rng):
    bpm = 124; b = 60 / bpm; bar = 4 * b
    prog = [[57, 60, 64], [53, 57, 60], [48, 52, 55], [55, 59, 62]]  # Am F C G
    kick_b, hats, claps, stabs, bass, lead = (np.zeros(N) for _ in range(6))
    beats = []
    n_beats = int(DUR / b)
    for k in range(n_beats):
        t0 = k * b
        if k >= 4:
            put(kick_b, t0, kick(1.1, 0.3)); beats.append(t0)
        if k >= 8:
            put(hats, t0 + b / 2, hat(rng, open_=True), 0.6)
        if k >= 8 and k % 2 == 1:
            put(claps, t0, clap(rng))
    for i in range(int(DUR / bar) + 1):
        ch = prog[i % 4]
        for e in range(8):
            t0 = i * bar + e * b / 2
            if e % 2 == 1:
                for m in ch:
                    put(stabs, t0, supersaw(hz(m), b * 0.4), 0.4)
                put(bass, t0, np.sin(2 * np.pi * hz(ch[0] - 24) * tt(b / 2)) * env(tt(b / 2), 0.003, 0.2, 0.6, b / 2 - 0.02))
        if i >= 2:
            notes = [ch[0] + 12, ch[1] + 12, ch[2] + 12, ch[1] + 24]
            for e in range(4):
                put(lead, i * bar + e * b * (1 if e < 2 else 0.75) + (0 if e < 2 else b / 2), pluck_ks(hz(notes[e]), 0.4, rng, 0.993), 0.8)
    sc = sidechain(N, beats, 0.7)
    intro = np.clip(np.arange(N) / (SR * 8 * b), 0, 1)
    stabs = lp(stabs, 2500) * (1 - intro) + stabs * intro
    return finish([(kick_b, 1.0, 0), (hats, 0.18, 0.1), (claps, 0.35, 0.3), (stabs * sc, 0.45, 0.4),
                   (bass * sc, 0.5, 0), (lead, 0.3, 0.5)], rng, 0.3, 1.6)


def g_synthwave(rng):
    bpm = 100; b = 60 / bpm; bar = 4 * b
    prog = [[50, 53, 57], [46, 50, 53], [48, 52, 55], [45, 48, 52]]  # Dm Bb C Am
    drums, snr, bass, pads, lead = (np.zeros(N) for _ in range(5))
    for k in range(int(DUR / b)):
        t0 = k * b
        if k % 2 == 0:
            put(drums, t0, kick(0.9, 0.4))
        else:
            s = snare(rng, 200, 0.5)
            put(snr, t0, s * (np.arange(len(s)) < SR * 0.32))  # gated big snare
        put(drums, t0 + b / 2, hat(rng), 0.25)
    for i in range(int(DUR / bar) + 1):
        ch = prog[i % 4]
        put(pads, i * bar, pad([hz(m) for m in ch] + [hz(ch[0] + 12)], bar, 2200, 0.4, 0.006))
        for e in range(8):
            m = ch[0] - 12 + (12 if e % 2 else 0)
            tb = tt(b / 2)
            put(bass, i * bar + e * b / 2, lp(saw(hz(m), tb, 20), 900) * env(tb, 0.003, 0.15, 0.3, b / 2 - 0.03))
        if i >= 2 and i % 2 == 0:
            mel = [ch[2] + 12, ch[1] + 12, ch[0] + 12, ch[1] + 12]
            for e, m in enumerate(mel):
                tl_ = tt(b * 0.95)
                vib = 1 + 0.004 * np.sin(2 * np.pi * 5.5 * tl_) * np.minimum(1, tl_ / 0.3)
                tone = lp(sum(np.sin(2 * np.pi * np.cumsum(hz(m) * k * vib) / SR) / k for k in range(1, 8)), 3000)
                put(lead, i * bar + e * b * 2, tone * env(tl_, 0.02, 2, 0.8, b * 1.8, 0.1))
    snr = lp(snr + 0.6 * reverb(snr, rng, 0.9), 6500)
    return finish([(drums, 0.9, 0.05), (snr, 0.32, 0.2), (bass, 0.55, 0), (pads, 0.4, 0.5), (lead, 0.35, 0.6)], rng, 0.32, 2.2)


def g_indian(rng):
    bpm = 96; b = 60 / bpm; bar = 8 * (b / 2)  # keherwa: 8 matras on 8ths
    sa = 50  # D
    # phrases below use the bhairavi-like scale 0 1 3 5 7 8 10 12 (komal re, ga, dha, ni)
    drone, tab, sitar, bass, kik = (np.zeros(N) for _ in range(5))
    tt_ = np.arange(N) / SR
    for f, g in ((hz(sa - 12), 1.0), (hz(sa - 5), 0.7), (hz(sa), 0.8)):
        drone += g * lp(saw(f, tt_, 16), 1600) * (0.75 + 0.25 * np.sin(2 * np.pi * (0.3 + rng.random() * 0.3) * tt_))
    theka = ["dha", "ge", "na", "ti", "na", "ka", "dhi", "na"]
    for k in range(int(DUR / (b / 2))):
        t0 = k * b / 2
        if t0 > 1.5:
            put(tab, t0, tabla(theka[k % 8], rng), 0.9 if k % 8 == 0 else 0.7)
        if k % 8 == 0 and t0 > 6:
            put(kik, t0, kick(0.7, 0.4))
    phrase_bars = [(2, [7, 6, 5, 3, 1, 0]), (4, [3, 5, 7, 8, 7, 5]), (6, [10, 8, 7, 5, 3, 5]), (8, [12, 10, 8, 7, 5, 3]), (10, [5, 3, 1, 0, 1, 0])]
    for start_bar, deg in phrase_bars:
        for i, d in enumerate(deg):
            t0 = start_bar * bar / 2 + i * b * (0.5 if i < 4 else 1)
            put(sitar, t0, pluck_ks(hz(sa + 12 + d), 0.8, rng, 0.997, 0.2))  # d = scale degree in semitones
    for i in range(int(DUR / (b * 2))):
        put(bass, i * b * 2, np.sin(2 * np.pi * hz(sa - 24) * tt(b * 1.9)) * env(tt(b * 1.9), 0.01, 0.8, 0.4, b * 1.8))
    sitar, tab = lp(sitar, 5000), lp(tab, 7000)
    return finish([(drone, 0.22, 0.4), (tab, 0.8, 0.15), (sitar, 0.55, 0.45), (bass, 0.4, 0), (kik, 0.45, 0)], rng, 0.3, 2.0)


def g_cinematic(rng):
    bpm = 88; b = 60 / bpm; bar = 4 * b
    prog = [[50, 53, 57], [46, 50, 53], [41, 45, 48], [48, 52, 55]]  # Dm Bb F C
    perc, ost, braam, strings = (np.zeros(N) for _ in range(4))
    for i in range(int(DUR / bar) + 1):
        t0 = i * bar
        ch = prog[i % 4]
        put(braam, t0, pad([hz(ch[0] - 12), hz(ch[0] - 24), hz(ch[1] - 12)], bar * 0.9, 700, 0.25, 0.01) * 1.0)
        put(strings, t0, pad([hz(m + 12) for m in ch], bar, 3000, 1.0, 0.003))
        hits = [0, 1.5, 2, 3, 3.5] if i >= 2 else [0, 2]
        for h in hits:
            put(perc, t0 + h * b, tom(70 if h in (0, 2) else 110, 0.6), 1.0 if h == 0 else 0.6)
        for e in range(8):
            tb = tt(b / 2)
            put(ost, t0 + e * b / 2, lp(saw(hz(ch[0] - 12 + (7 if e % 4 == 2 else 0)), tb, 18), 1200) * env(tb, 0.004, 0.12, 0.0))
    rise = np.zeros(N)
    t_r = tt(3.0)
    put(rise, DUR - 4.5, hp(rng.standard_normal(t_r.size), 2000) * (t_r / 3.0) ** 2)
    return finish([(perc, 1.0, 0.6), (ost, 0.4, 0.25), (braam, 0.55, 0.5), (strings, 0.35, 0.7), (rise, 0.2, 0.5)], rng, 0.45, 3.0)


def g_trap(rng):
    bpm = 140; b = 60 / bpm; bar = 4 * b
    roots = [41, 41, 44, 39]  # F F Ab Eb (minor feel)
    k808, snr, hats, bell, padb = (np.zeros(N) for _ in range(5))
    for i in range(int(DUR / bar) + 1):
        t0 = i * bar
        r = roots[i % 4]
        for pos, ln in ((0, 1.2), (1.75, 0.6), (2.5, 1.0)):
            put(k808, t0 + pos * b, bass808(hz(r - 12), ln * b))
            put(k808, t0 + pos * b, kick(1.0, 0.12), 0.5)
        put(snr, t0 + 2 * b, clap(rng)); put(snr, t0 + 2 * b, snare(rng, 210, 0.12), 0.6)
        for s in range(16):
            ts = t0 + s * b / 4
            if i >= 1 and s in (14, 15) and i % 2:
                for r3 in range(3):
                    put(hats, ts + r3 * b / 12, hat(rng, 0.015), 0.7)
            else:
                put(hats, ts, hat(rng, 0.02), 0.9 if s % 4 == 0 else 0.55)
        mel = [r + 24, r + 27, r + 31, r + 29]
        if i >= 1:
            for e, m in enumerate(mel):
                put(bell, t0 + e * b, fm_bell(hz(m), b * 0.9, 2.5, 3.5, 0.6), 0.8)
        put(padb, t0, pad([hz(r + 12), hz(r + 15), hz(r + 19)], bar, 1200, 0.8))
    return finish([(k808, 1.0, 0), (snr, 0.45, 0.2), (hats, 0.25, 0.05), (bell, 0.35, 0.5), (padb, 0.22, 0.6)], rng, 0.28, 1.8)


def g_lofi(rng):
    bpm = 80; b = 60 / bpm; bar = 4 * b
    prog = [[50, 53, 57, 60, 64], [43, 47, 53, 57, 60], [48, 52, 55, 59, 62], [45, 49, 52, 55, 58]]  # Dm9 G13 Cmaj9 A7b9-ish
    keys, drums, bass, crackle = (np.zeros(N) for _ in range(4))
    swing = 0.62
    for i in range(int(DUR / bar) + 1):
        t0 = i * bar
        ch = prog[i % 4]
        for j, m in enumerate(ch):
            put(keys, t0 + j * 0.018, rhodes(hz(m), bar * 0.95), 0.7)
        for e in range(8):
            ts = t0 + (e // 2) * b + (0 if e % 2 == 0 else b * swing)
            if e in (0, 5):
                put(drums, ts, kick(0.6, 0.3))
            if e in (2, 6):
                put(drums, ts, snare(rng, 180, 0.12, 0.7), 0.7)
            put(drums, ts, hat(rng, 0.025), 0.22)
        for e, m in enumerate([ch[0] - 12, ch[0] - 12, ch[2] - 12, ch[1] - 12]):
            tb = tt(b * 0.9)
            put(bass, t0 + e * b, np.sin(2 * np.pi * hz(m) * tb) * env(tb, 0.01, 0.6, 0.5, b * 0.8))
    tN = np.arange(N) / SR
    crackle += lp(rng.standard_normal(N), 5000) * 0.04
    idx = rng.integers(0, N, 900)
    crackle[idx] += rng.uniform(-1, 1, idx.size)
    wow = 1 + 0.003 * np.sin(2 * np.pi * 0.5 * tN)
    keys = np.interp(np.cumsum(wow) - wow[0], np.arange(N), keys)  # tape wow
    return finish([(keys, 0.6, 0.4), (drums, 0.75, 0.05), (bass, 0.5, 0), (crackle, 0.12, 0)], rng, 0.25, 1.4, master_lp=4200)


def g_piano(rng):
    bpm = 72; b = 60 / bpm; bar = 4 * b
    prog = [[57, 60, 64], [53, 57, 60], [48, 52, 55], [55, 59, 62]]  # Am F C G
    pno, padb, shk, sub = (np.zeros(N) for _ in range(4))
    for i in range(int(DUR / bar) + 1):
        t0 = i * bar
        ch = prog[i % 4]
        put(pno, t0, piano(hz(ch[0] - 12), bar), 0.9)
        arp = [ch[0], ch[1], ch[2], ch[1] + 12, ch[2], ch[1], ch[0] + 12, ch[2]]
        for e, m in enumerate(arp):
            put(pno, t0 + e * b / 2, piano(hz(m), b), 0.55)
        if i >= 2:
            put(pno, t0, piano(hz(ch[2] + 12), bar), 0.4)
        put(padb, t0, pad([hz(m) for m in ch], bar, 1100, 1.2))
        put(sub, t0, np.sin(2 * np.pi * hz(ch[0] - 24) * tt(bar)) * env(tt(bar), 0.8, 5, 1.0, bar - 0.3, 0.3))
        for e in range(8):
            if i >= 2:
                put(shk, t0 + e * b / 2, hp(rng.standard_normal(int(SR * 0.06)), 6000) * np.exp(-np.arange(int(SR * 0.06)) / (SR * 0.02)), 0.4 if e % 2 else 0.25)
    return finish([(pno, 0.8, 0.6), (padb, 0.3, 0.6), (shk, 0.12, 0.2), (sub, 0.3, 0)], rng, 0.45, 2.6)


def _write(path, left, right, peak=0.7):
    make_audio._write(path, left, right, peak=peak)


if __name__ == "__main__":
    only = set(sys.argv[1:])
    gens = {"edm": g_edm, "synthwave": g_synthwave, "indian": g_indian, "cinematic": g_cinematic,
            "trap": g_trap, "lofi": g_lofi, "piano": g_piano}
    for i, name in enumerate(GENRES):
        if only and name not in only:
            continue
        rng = np.random.default_rng(100 + i)
        if name == "corporate":
            left, right = make_audio.music(DUR, 116, [[53, 57, 60], [60, 64, 67], [55, 59, 62], [57, 60, 64]], [41, 48, 43, 45])
        else:
            left, right = gens[name](rng)
        _write(OUT / f"music_{i}.wav", left, right)
        if i == 0:
            _write(OUT / "music.wav", left, right)
        print(i, name, flush=True)
