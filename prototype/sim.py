"""Throwaway prototype: does adaptive trial selection beat fixed ablation at finding a planted culprit?

Simulated pass/fail outcomes only; no agent or model runs. The worlds are close to the inference
model, so these results are optimistic. Run: python sim.py 400
loo = remove one change at a time, oat = add one change at a time, both scored with the same inference.
"""
import itertools, sys, time
from multiprocessing import Pool
import numpy as np
K, T = 8, 12
HYP = [("null", ())] + [("one", (i,)) for i in range(K)] + [("and", p) for p in itertools.combinations(range(K), 2)] + [("or", p) for p in itertools.combinations(range(K), 2)]
CONF = np.array(list(itertools.product([0, 1], repeat=K)), dtype=bool)
def act(h, C):
    kind, s = h
    if kind == "null": return np.zeros(len(C), bool)
    sub = C[:, list(s)]
    return sub.any(1) if kind == "or" else sub.all(1)
ACT = np.array([act(h, CONF) for h in HYP])                    # H x 256
PRIOR = np.array([.1] + [.6 / K] * K + [.15 / 28] * 28 + [.15 / 28] * 28)
BASE = np.linspace(-2, 4, 9); WB = np.exp(-.5 * ((BASE - 1.2) / 1.3) ** 2); WB /= WB.sum()
EFF = np.array([1., 2., 3.])
sig = lambda x: 1 / (1 + np.exp(-x))
P0 = sig(BASE); P1 = sig(BASE[None] - EFF[:, None])            # E x B
def infer(S, F):
    """S,F: configs x tasks counts -> posterior over hyps, predictive pass prob (H,T) active/inactive"""
    A = ACT.astype(float)
    sa, fa = A @ S, A @ F; si, fi = S.sum(0) - sa, F.sum(0) - fa  # H x T
    ll = (si[..., None] * np.log(P0) + fi[..., None] * np.log(1 - P0))[:, None] + sa[:, None, :, None] * np.log(P1)[None, :, None] + fa[:, None, :, None] * np.log(1 - P1)[None, :, None]
    ll = ll + np.log(WB); m = ll.max(-1, keepdims=True); w = np.exp(ll - m); z = w.sum(-1)
    le = (np.log(z) + m[..., 0]).sum(-1)                       # H x E
    pin = (w * P0).sum(-1) / z; pac = (w * P1[None, :, None]).sum(-1) / z
    we = np.exp(le - le.max(1, keepdims=True)); lh = np.log(we.mean(1)) + le.max(1); we /= we.sum(1, keepdims=True)
    post = np.log(PRIOR) + lh; post = np.exp(post - post.max()); post /= post.sum()
    return post, (we[..., None] * pin).sum(1), (we[..., None] * pac).sum(1)
Hb = lambda p: -(p * np.log(p) + (1 - p) * np.log(1 - p))
def world(rng, kind, drop):
    base = rng.normal(1.2, 1.0, T); s = tuple(sorted(rng.choice(K, 1 if kind in ("one", "null") else 2, replace=False)))
    h = ("null", ()) if kind == "null" else (kind, s); a = act(h, CONF)
    eff = np.clip(rng.normal(drop, .4 * drop, T), 0, None)     # effect varies by task (model is misspecified on purpose)
    return HYP.index(h), sig(base[None] - a[:, None] * eff[None])
def adaptive(rng, P, budget, stop=.95):
    S = np.zeros((256, T)); F = S.copy(); n = 0
    def run(c, t):
        nonlocal n
        y = rng.random(len(c)) < P[c, t]; np.add.at(S, (c, t), y); np.add.at(F, (c, t), ~y); n += len(c)
    t = np.arange(T)
    for c in (0, 255): run(np.full(T, c), t)
    while True:
        post, pin, pac = infer(S, F)
        if n >= budget or post.max() >= stop: return post, n
        p = np.where(ACT[:, :, None], pac[:, None], pin[:, None])   # H x C x T
        mi = Hb((post[:, None, None] * p).sum(0)) - (post[:, None, None] * Hb(p)).sum(0)
        run((mi + 1e-9 * rng.random(mi.shape)).argmax(0), t)
def fixed(rng, P, reps, design):
    S = np.zeros((256, T)); F = S.copy()
    if design == "loo": cs = [0, 255] + [255 - (1 << i) for i in range(K)]  # drop one change at a time
    if design == "oat": cs = [0, 255] + [1 << i for i in range(K)]          # add one change at a time
    if design == "random": cs = [0, 255] + list(rng.choice(np.arange(1, 255), K, replace=False))
    for c in cs:
        s = rng.binomial(reps, P[c]); S[c] += s; F[c] += reps - s
    return S, F, len(cs) * T * reps
def job(a):
    seed, kind, drop = a; out = {}
    rng = np.random.default_rng(seed); truth, P = world(rng, kind, drop)
    for b in (120, 240, 480):
        post, n = adaptive(rng, P, b); g = post.argmax(); out[f"adaptive<={b}"] = (g == truth, n, post.max() >= .95, g == truth and post.max() >= .95)
    for r in (1, 2, 4):
        for d in ("loo", "oat", "random"):
            S, F, n = fixed(rng, P, r, d); post, *_ = infer(S, F); g = post.argmax(); out[f"{d}+same math={n}"] = (g == truth, n, post.max() >= .95, g == truth and post.max() >= .95)
    return kind, drop, out
if __name__ == "__main__":
    t0 = time.time(); N = int(sys.argv[1]); jobs = [(1000 * i + j, k, d) for j, (k, d) in enumerate([("one", 2.), ("and", 2.), ("or", 2.), ("one", 1.), ("null", 0.)]) for i in range(N)]
    with Pool(8) as p: R = p.map(job, jobs, chunksize=4)
    keys = list(R[0][2])
    for kind, d in dict.fromkeys((r[0], r[1]) for r in R):
        print(f"\n== culprit={kind} effect(logit)={d} N={N}\n{'method':26}{'right':>7}{'trials':>8}{'claimed':>9}{'right|claimed':>15}")
        for k in keys:
            v = np.array([r[2][k] for r in R if r[0] == kind and r[1] == d], float); cl = v[:, 2].sum()
            print(f"{k:26}{v[:,0].mean():7.2f}{v[:,1].mean():8.0f}{v[:,2].mean():9.2f}{(v[:,3].sum()/cl if cl else float('nan')):15.2f}")
    print("seconds", round(time.time() - t0))
