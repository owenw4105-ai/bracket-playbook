"""Bracket engine: tournament structure, Monte Carlo, public-field model,
candidate brackets, scoring and portfolio optimization.

A bracket is 63 numbers: the winner (a position 0-63) of each game.
Positions follow the printed bracket: regions W, X, Y, Z; inside a region the
seeds run 1,16,8,9,5,12,4,13,6,11,3,14,7,10,2,15. Games 0-31 are the Round of
64 (positions 2g, 2g+1), games 32-47 the Round of 32, and so on; game 62 is
the title game. The Final Four pairs W with X and Y with Z, as in Kaggle's
slot file, so every bracket this makes is a legal bracket."""
import numpy as np, pandas as pd

SEED_ORDER = [1, 16, 8, 9, 5, 12, 4, 13, 6, 11, 3, 14, 7, 10, 2, 15]
REGIONS = ['W', 'X', 'Y', 'Z']
ROUND_PTS = np.array([10, 20, 40, 80, 160, 320])
ROUND_NAMES = ['Round of 64', 'Round of 32', 'Sweet 16', 'Elite 8', 'Final Four', 'Champion']
GAME_ROUND = np.repeat(np.arange(6), [32, 16, 8, 4, 2, 1])
GAME_PTS = ROUND_PTS[GAME_ROUND].astype(np.int16)
ROUND_START = [0, 32, 48, 56, 60, 62, 63]

def children(g):
    """The two games (or, in round 1, the two positions) that feed game g."""
    r = GAME_ROUND[g]
    if r == 0: return 2 * g, 2 * g + 1
    i = g - ROUND_START[r]; base = ROUND_START[r - 1]
    return base + 2 * i, base + 2 * i + 1

# ------------------------------------------------------------------ field
def field_from_seeds(seeds, first_four_winners=None):
    """seeds: DataFrame with Seed (e.g. 'W01', 'X11a') and TeamID for one season.
    first_four_winners: set of TeamIDs that won play-in games (if a play-in seed
    has no winner given, the caller must resolve it). Returns a 64-row DataFrame
    in bracket position order with Region, Seed, TeamID."""
    s = seeds.copy()
    s['Region'] = s.Seed.str[0]; s['SeedNum'] = s.Seed.str[1:3].astype(int)
    pi = s.Seed.str.len() > 3
    if pi.any():
        if first_four_winners is None: raise ValueError("play-in games not resolved")
        s = s[~pi | s.TeamID.isin(first_four_winners)]
    rows = []
    for r in REGIONS:
        for sd in SEED_ORDER:
            t = s[(s.Region == r) & (s.SeedNum == sd)]
            if len(t) != 1: raise ValueError(f"need exactly one team for {r}{sd:02d}, found {len(t)}")
            rows.append({'Region': r, 'Seed': sd, 'TeamID': int(t.TeamID.iloc[0])})
    return pd.DataFrame(rows)

def bracket_from_results(field, results):
    """Actual tournament as a 63-game bracket (results: Kaggle compact results for the season)."""
    pos = {t: i for i, t in enumerate(field.TeamID)}
    win = {}
    for w, l in zip(results.WTeamID, results.LTeamID):
        if w in pos and l in pos: win[frozenset((pos[w], pos[l]))] = pos[w]
    wins = pd.Series(list(win.values())).value_counts()
    out = np.empty(63, dtype=np.int16)
    for g in range(63):
        a, b = children(g)
        if GAME_ROUND[g] > 0: a, b = out[a], out[b]
        key = frozenset((a, b))
        if key in win: out[g] = win[key]
        else:   # game not played (2021 VCU-Oregon, no contest): the team that played on advances
            out[g] = a if wins.get(a, 0) > wins.get(b, 0) else b
    return out

def first_four_mask(results, seeds):
    """True for play-in games: both teams hold the same play-in seed (e.g. W16a vs W16b).
    Day numbers can't be used: in 2021 the play-in games were on day 136."""
    sd = seeds.set_index(['Season', 'TeamID']).Seed
    a = [sd.get((s, t), '') for s, t in zip(results.Season, results.WTeamID)]
    b = [sd.get((s, t), '') for s, t in zip(results.Season, results.LTeamID)]
    return pd.Series([len(x) > 3 and x[:3] == y[:3] for x, y in zip(a, b)], index=results.index)

# ------------------------------------------------------------------ simulation
def simulate(P, n, rng):
    """P[i, j] = chance position i beats position j. Returns n x 63 winners."""
    W = np.empty((n, 63), dtype=np.int16)
    for g in range(63):
        a, b = children(g)
        if GAME_ROUND[g] == 0:
            W[:, g] = np.where(rng.random(n) < P[a, b], a, b)
        else:
            A, B = W[:, a], W[:, b]
            W[:, g] = np.where(rng.random(n) < P[A, B], A, B)
    return W

def chalk(P, forced=None):
    """Most likely pick in every game. forced: {position: round reached} to push a
    team through (e.g. {pos: 6} makes it champion)."""
    forced = forced or {}
    out = np.empty(63, dtype=np.int16)
    for g in range(63):
        a, b = children(g)
        if GAME_ROUND[g] > 0: a, b = out[a], out[b]
        r = GAME_ROUND[g] + 1
        fa, fb = forced.get(int(a), 0) >= r, forced.get(int(b), 0) >= r
        out[g] = a if fa else b if fb else (a if P[a, b] >= .5 else b)
    return out

_idx = np.arange(64)
OPP_MASK = [((_idx[:, None] // 2 ** (r + 1)) == (_idx[None, :] // 2 ** (r + 1))) &
            ((_idx[:, None] // 2 ** r) != (_idx[None, :] // 2 ** r)) for r in range(6)]

def exact_advance(P):
    """64 x 6 table of exact chances each position wins a game in each round (no simulation)."""
    A = np.ones(64); out = np.empty((64, 6))
    for r in range(6):
        A = A * ((P * OPP_MASK[r]) @ A); out[:, r] = A
    return out

def fit_public(target, iters=200):
    """Build a public pick model from ESPN Who Picked Whom shares.
    target: 64 x 6 shares of entries picking each team to win in each round
    (columns: Round of 64, 32, Sweet 16, Elite 8, Final Four, title; NaN allowed).
    Finds one 'popularity' number per team so that picking games by popularity
    reproduces those shares. Returns the public win-probability matrix."""
    from scipy.optimize import least_squares
    t = np.clip(np.asarray(target, float), 1e-4, 1 - 1e-4); ok = ~np.isnan(t)
    def resid(s):
        A = exact_advance(sigmoid(s[:, None] - s[None, :]))
        return (A - np.where(ok, t, .5))[ok]
    s0 = logit(np.where(ok[:, 0], t[:, 0], .5))
    s = least_squares(resid, s0, max_nfev=iters * 65).x
    return sigmoid(s[:, None] - s[None, :])

def fit_public_pairs(teams, pairs):
    """Public pick model from ESPN "People's Bracket" screenshots.
    teams: list of 64 team names in bracket position order.
    pairs: DataFrame with TeamA, PctA, TeamB, PctB (one row per matchup shown; the
    63 games of the people's bracket link every team). Each split fixes how much more
    popular A is than B; solved by least squares. Returns the public matrix."""
    idx = {t: i for i, t in enumerate(teams)}
    missing = sorted({t for t in pd.concat([pairs.TeamA, pairs.TeamB]) if t not in idx})
    if missing: raise ValueError(f"names not in the field: {missing}")
    X = np.zeros((len(pairs) + 1, 64)); y = np.zeros(len(pairs) + 1)
    for k, r in enumerate(pairs.itertuples()):
        p = r.PctA / (r.PctA + r.PctB)
        X[k, idx[r.TeamA]], X[k, idx[r.TeamB]], y[k] = 1, -1, logit(p)
    X[-1, :] = 1                                   # pin the average popularity at 0
    s = np.linalg.lstsq(X, y, rcond=None)[0]
    linked = np.zeros(64, bool); linked[[idx[t] for t in pd.concat([pairs.TeamA, pairs.TeamB])]] = True
    if not linked.all(): raise ValueError("some teams appear in no matchup")
    return sigmoid(s[:, None] - s[None, :])

def advance_probs(W):
    """64 x 6 table: share of simulations where each position wins a game in each round."""
    T = np.zeros((64, 6))
    for r in range(6):
        cols = W[:, ROUND_START[r]:ROUND_START[r + 1]]
        T[:, r] = np.bincount(cols.ravel(), minlength=64) / len(W)
    return T

# ------------------------------------------------------------------ models
def logit(p): p = np.clip(p, 1e-6, 1 - 1e-6); return np.log(p / (1 - p))
def sigmoid(x): return 1 / (1 + np.exp(-x))

def model_matrix(rating, coef):
    """Win probability from a rating difference (logistic regression on the difference)."""
    d = rating[:, None] - rating[None, :]
    return sigmoid(coef * d)

def public_matrix(P, seeds, sharp=1.0, seed_w=0.12):
    """Assumed model of how the public picks: leans on the model's favorite but
    with a pull toward the better seed. Defaults matched to ESPN 2019 pick shares
    (all four 1-seeds in the Sweet 16 on 73.6% of entries; 1-seeds to the Elite 8 on 64-86%).
    In March, replace with ESPN Who Picked Whom numbers via fit_public()."""
    return sigmoid(sharp * logit(P) + seed_w * (seeds[None, :] - seeds[:, None]))

# ------------------------------------------------------------------ scoring
def score(B, O):
    """B: brackets x 63 picks, O: outcomes x 63 winners -> brackets x outcomes ESPN points."""
    S = np.zeros((len(B), len(O)), dtype=np.int16)
    for g in range(63):
        S += (B[:, g][:, None] == O[:, g][None, :]) * GAME_PTS[g]
    return S

# ------------------------------------------------------------------ candidates
def candidates(P, Ppub, rng, n_sample=2500, champs=12):
    """A varied pool of legal brackets: chalk, chalk with each likely champion forced
    through, and samples from tilted versions of the model (bolder, and leaning away
    from what the public picks)."""
    out = [chalk(P)]
    W = simulate(P, 20000, rng); T = advance_probs(W)
    top = np.argsort(-T[:, 5])[:champs]
    for c in top:
        out.append(chalk(P, {int(c): 6}))
        for c2 in top[:6]:                                  # champion + other finalist
            if c2 != c and (c < 32) != (c2 < 32): out.append(chalk(P, {int(c): 6, int(c2): 5}))
    lp, lq = logit(P), logit(Ppub)
    for temp, lev in [(0.6, 0.0), (0.8, 0.3), (1.0, 0.0), (1.0, 0.4), (1.2, 0.6), (1.5, 0.4)]:
        Q = sigmoid((lp - lev * (lq - lp)) / temp)
        out.extend(simulate(Q, n_sample // 6, rng))
    B = np.unique(np.array(out, dtype=np.int16), axis=0)
    return B

# ------------------------------------------------------------------ targets and optimizer
def targets(pub_scores, goal, pool_size=None, n_ours=25, rng=None, pct=99.0):
    """Score to beat in each simulated tournament.
    goal='espn': the public field's top-1% line. goal='pool': best score among the
    other entries in a pool of pool_size total entries."""
    if goal == 'espn':
        return np.percentile(pub_scores, pct, axis=0)
    k = max(int(pool_size) - n_ours, 1)
    idx = rng.integers(0, pub_scores.shape[0], size=(k, pub_scores.shape[1]))
    return np.take_along_axis(pub_scores, idx, axis=0).max(axis=0)

def optimize(cand_scores, target, k, goal):
    """Greedy: add the bracket that most raises P(our best >= target) (espn) or
    P(our best > target, ties count half) (pool). Returns chosen indices and the
    success chance after each pick."""
    best = np.full(cand_scores.shape[1], -1, dtype=np.int16); chosen, path = [], []
    for _ in range(k):
        nb = np.maximum(cand_scores, best[None, :])
        if goal == 'espn': val = (nb >= target).mean(1)
        else:              val = (nb > target).mean(1) + 0.5 * (nb == target).mean(1)
        val[chosen] = -1
        i = int(np.argmax(val)); chosen.append(i); path.append(float(val[i]))
        best = np.maximum(best, cand_scores[i])
    return chosen, path
