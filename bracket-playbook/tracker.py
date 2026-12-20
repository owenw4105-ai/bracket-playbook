"""Live tracker: which games are done, and how every bracket is scoring.

Results come from two places, merged:
- ESPN's public scoreboard (automatic, while the tournament is on), matched by ESPN team ID
  from team_logos.csv. Only games between two teams that actually meet in the bracket count.
- fields/<year>_results.csv with columns Winner,Loser (team names exactly as in the field file).
  Use it to fix anything by hand; it wins over ESPN.

A result is stored as an array of 63 game winners (team positions 0-63), -1 = not played yet."""
import json, urllib.request
import numpy as np, pandas as pd
import mm_engine as E

SCOREBOARD = ("https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/"
              "scoreboard?dates={day}&groups={grp}&limit=400")

def fetch_day(day):
    """All finished games for one date (YYYYMMDD) as a list of (winner_espn_id, loser_espn_id)."""
    out = set()
    for grp in (100, 50):                     # 100 = NCAA tournament, 50 = all Division I (backup)
        try:
            req = urllib.request.Request(SCOREBOARD.format(day=day, grp=grp), headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=8) as r:
                out |= set(parse_scoreboard(json.load(r)))
        except Exception:
            continue
    return sorted(out)

def _score(c):
    s = c.get('score')
    if isinstance(s, dict): s = s.get('value', s.get('displayValue'))
    try: return float(s)
    except (TypeError, ValueError): return None

def parse_scoreboard(js):
    for ev in js.get('events', []) or []:
        comps = ev.get('competitions') or []
        if not comps: continue
        comp = comps[0]
        status = (comp.get('status') or ev.get('status') or {}).get('type', {})
        if not status.get('completed'): continue
        cs = comp.get('competitors') or []
        if len(cs) != 2: continue
        ids = [str((c.get('team') or {}).get('id') or c.get('id') or '') for c in cs]
        if not all(ids): continue
        w = [bool(c.get('winner')) for c in cs]
        if w[0] == w[1]:
            s = [_score(c) for c in cs]
            if None in s or s[0] == s[1]: continue
            w = [s[0] > s[1], s[1] > s[0]]
        yield (ids[0], ids[1]) if w[0] else (ids[1], ids[0])

def resolve(pairs):
    """pairs: {frozenset((pos_a, pos_b)): winner_pos} -> 63 winners, -1 where not played."""
    out = np.full(63, -1, dtype=np.int16)
    for g in range(63):
        a, c = E.children(g)
        if E.GAME_ROUND[g] > 0:
            a, c = out[a], out[c]
            if a < 0 or c < 0: continue
        w = pairs.get(frozenset((int(a), int(c))))
        if w is not None: out[g] = w
    return out

def pairs_from_espn(games, espn_id_to_pos):
    p = {}
    for w, l in games:
        if w in espn_id_to_pos and l in espn_id_to_pos:
            a, b = espn_id_to_pos[w], espn_id_to_pos[l]
            p[frozenset((a, b))] = a
    return p

def pairs_from_file(df, name_to_pos):
    p, bad = {}, []
    for w, l in zip(df.Winner.astype(str).str.strip(), df.Loser.astype(str).str.strip()):
        if w in name_to_pos and l in name_to_pos:
            p[frozenset((name_to_pos[w], name_to_pos[l]))] = name_to_pos[w]
        else: bad.append(f"{w} over {l}")
    return p, bad

def eliminated(res):
    out = np.zeros(64, bool)
    for g in np.where(res >= 0)[0]:
        a, c = E.children(g)
        if E.GAME_ROUND[g] > 0: a, c = res[a], res[c]
        out[c if res[g] == a else a] = True
    return out

def standings(B, res):
    """Score so far, best possible score, and whether the champion pick is still alive, per bracket."""
    done = res >= 0
    out = eliminated(res)
    score = ((B == res[None, :]) & done[None, :]) @ E.GAME_PTS.astype(int)
    still = (~done[None, :]) & ~out[B]
    best = score + still @ E.GAME_PTS.astype(int)
    return score.astype(int), best.astype(int), ~out[B[:, 62]]

def pick_status(b, res):
    """Per game: 'hit', 'miss' (wrong or team already out) or '' (still to play)."""
    out = eliminated(res)
    return ['hit' if res[g] >= 0 and b[g] == res[g] else 'miss' if (res[g] >= 0 or out[b[g]]) else '' for g in range(63)]
