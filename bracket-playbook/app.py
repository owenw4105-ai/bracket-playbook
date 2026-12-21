"""Bracket Playbook: build coordinated ESPN Tournament Challenge brackets for a group.
Run locally:  streamlit run app.py

Flow: start a group (name + how many people) -> one link for the whole group ->
each person claims a set of brackets -> enters them round by round on ESPN.
Groups, claims and progress are saved in the groups/ folder (see group_store.py)."""
import streamlit as st, pandas as pd, numpy as np, json, os, glob, html, secrets, re
import datetime as dt
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor
import mm_engine as E
import group_store as G
import tracker as T

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(HERE, 'app_config.json')))
YEARS = CFG.get('years', {})
CT = ZoneInfo('America/Chicago')
PUB_COLS = ['Pub_R32', 'Pub_S16', 'Pub_E8', 'Pub_F4', 'Pub_Final', 'Pub_Champ']
ADVANCES_TO = ['Round of 32', 'Sweet 16', 'Elite 8', 'Final Four', 'Title game', 'Champion']
ROUND_LABELS = ['Round of 64', 'Round of 32', 'Sweet 16', 'Elite 8', 'Final Four', 'Championship']
esc = html.escape
qp = st.query_params
code = G.clean_code(qp.get('g', ''))
set_view = qp.get('set')

st.set_page_config(page_title="Bracket Playbook", page_icon="🏀", layout="centered", initial_sidebar_state="collapsed")
CSS = open(os.path.join(HERE, 'style.css')).read()
st.markdown(f"<style>{CSS}</style>", unsafe_allow_html=True)

def go(**params):
    st.query_params.clear()
    for k, v in params.items():
        if v is not None: st.query_params[k] = str(v)
    st.rerun()

# ------------------------------------------------------------------ data + build (unchanged engine call order)
FIELDS = sorted(os.path.basename(f)[:-4] for f in glob.glob(os.path.join(HERE, 'fields', '*.csv'))
                if 'TEMPLATE' not in f and not f.endswith(('_public.csv', '_results.csv')))

@st.cache_data
def load_field(name):
    df = pd.read_csv(os.path.join(HERE, 'fields', name + '.csv'))
    problems = []
    if len(df) != 64: problems.append(f"needs 64 teams, has {len(df)}")
    for s in E.REGIONS:
        if sorted(df[df.Slot == s].Seed.tolist()) != list(range(1, 17)): problems.append(f"slot {s} needs seeds 1-16 once each")
    if pd.to_numeric(df.BADJ_EM, errors='coerce').isna().any(): problems.append("every team needs a BADJ_EM number")
    if problems: return None, problems
    order = {(s, sd): i for i, (s, sd) in enumerate((s, sd) for s in E.REGIONS for sd in E.SEED_ORDER)}
    df['pos'] = [order[(s, sd)] for s, sd in zip(df.Slot, df.Seed)]
    return df.sort_values('pos').reset_index(drop=True), []

@st.cache_data(show_spinner="Simulating the tournament and building your brackets… (20 seconds to 2 minutes for big groups)")
def build(field_name, total, goal, pool, sims, seed):
    f, _ = load_field(field_name)
    rng = np.random.default_rng(seed)
    P = E.model_matrix(f.BADJ_EM.to_numpy(float), CFG['coef_per_point'])
    pairs_file = os.path.join(HERE, 'fields', field_name + '_public.csv')
    pub_given = f[PUB_COLS].apply(pd.to_numeric, errors='coerce') / 100 if set(PUB_COLS) <= set(f.columns) else None
    pf = pd.read_csv(pairs_file) if os.path.exists(pairs_file) else None
    if pf is not None and 'Team' in pf.columns and set(PUB_COLS) & set(pf.columns):
        tgt = f[['Team']].merge(pf, on='Team', how='left').reindex(columns=PUB_COLS).apply(pd.to_numeric, errors='coerce') / 100
        Ppub, pub_source = E.fit_public(tgt.to_numpy()), "ESPN Who Picked Whom numbers"
    elif pf is not None and 'TeamA' in pf.columns:
        Ppub, pub_source = E.fit_public_pairs(f.Team.tolist(), pf), "ESPN People's Bracket picks"
    elif pub_given is not None and pub_given.notna().values.sum() >= 64:
        Ppub, pub_source = E.fit_public(pub_given.to_numpy()), "ESPN Who Picked Whom numbers"
    else:
        Ppub, pub_source = E.public_matrix(P, f.Seed.to_numpy(float)), "a built-in estimate of public picks"
    O = E.simulate(P, sims, rng)
    pub_scores = E.score(E.simulate(Ppub, 2000, rng), O)
    C = E.candidates(P, Ppub, rng, n_sample=max(2500, 6 * total))
    CS = E.score(C, O)
    tgt = E.targets(pub_scores, goal, pool, total, rng)
    idx, path = E.optimize(CS, tgt, min(total, len(C)), goal)
    return {'B': C[idx], 'path': path, 'model_adv': E.exact_advance(P), 'pub_adv': E.exact_advance(Ppub), 'pub_source': pub_source}

def hero(kicker, title, desc):
    st.markdown(f'<div class="bp-hero"><div class="bp-kicker">{esc(kicker)}</div><h1>{esc(title)}</h1>'
                f'<p>{esc(desc)}</p></div>', unsafe_allow_html=True)

def goal_text(s):
    return "the ESPN national top 1%" if s['goal'] == 'espn' else f"winning a {s['pool']:,}-entry pool"

def lock_time(year):
    v = YEARS.get(str(year), {}).get('lock')
    return dt.datetime.fromisoformat(v) if v else None

def countdown(year, extra=''):
    """'Brackets lock in …' banner, only before the lock time."""
    t = lock_time(year); now = dt.datetime.now(dt.timezone.utc)
    if not t or now >= t: return
    d = t - now; days, hrs, mins = d.days, d.seconds // 3600, d.seconds % 3600 // 60
    left = f"{days} day{'s' * (days != 1)}, {hrs} hr" if days else f"{hrs} hr {mins} min"
    when = t.astimezone(CT).strftime('%a %b %d, %I:%M %p CT').replace(' 0', ' ')
    st.markdown(f'<div class="bp-banner"><div>⏰ <strong>{year} brackets lock in {left}</strong></div>'
                f'<div class="bp-small">{esc(when)}{extra}</div></div>', unsafe_allow_html=True)

# ================================================================== HOME: start or open a group
if not code:
    hero("March Madness", "Bracket Playbook",
         "Smart brackets for your group. Start a group, send one link, and everyone claims their set of brackets.")
    _next = [y for y in sorted(YEARS) if (lock_time(y) or dt.datetime.min.replace(tzinfo=dt.timezone.utc)) > dt.datetime.now(dt.timezone.utc)]
    if _next: countdown(_next[0])
    with st.container(border=True):
        st.markdown("### Start a group")
        name = st.text_input("Group name", placeholder="Williams Family")
        people = st.number_input("How many people?", 1, 25, 4, help="Each person gets their own set of brackets.")
        with st.expander("More options"):
            per = st.number_input("Brackets per person", 1, 25, 25, help="ESPN allows up to 25 per account.")
            goal_lbl = st.radio("What are you trying to win?", ["ESPN national leaderboard (top 1%)", "A private pool"])
            pool = None
            if goal_lbl == "A private pool":
                pool = st.number_input("Total entries in that pool (yours included)", int(people * per) + 1, 100000, int(people * per) * 2)
            field = st.selectbox("Tournament year", FIELDS, index=len(FIELDS) - 1)
        if st.button("Create group", type="primary", width="stretch"):
            settings = {'field': field, 'people': int(people), 'per': int(per),
                        'goal': 'espn' if goal_lbl.startswith("ESPN") else 'pool', 'pool': int(pool) if pool else None,
                        'sims': 10000, 'seed': secrets.randbelow(9999) + 1}
            go(g=G.create(name or "My group", settings))
    with st.container(border=True):
        st.markdown("### Already have a group?")
        st.caption("Open the link you were sent, or type the group code here.")
        c = st.text_input("Group code", placeholder="williams-3fa2")
        if st.button("Open group", width="stretch") and c:
            go(g=G.clean_code(c))
    st.stop()

# ------------------------------------------------------------------ load the group
grp = G.load(code)
if grp is None:
    hero("Bracket Playbook", "Group not found", "Check the link or code, or start a new group.")
    if st.button("Go to the start page", width="stretch"): go()
    st.stop()
S = grp['settings']
field, problems = load_field(S['field'])
if problems: st.error("The tournament file has problems: " + "; ".join(problems)); st.stop()
total = S['people'] * S['per']
R = build(S['field'], total, S['goal'], S['pool'], S['sims'], S['seed'])
B = R['B']; owner = np.arange(len(B)) % S['people']
region_name = field.groupby('Slot').Region.first().to_dict()
seed_of = field.Seed.to_numpy(); team_of = field.Team.tolist()
label = lambda p: f"{team_of[p]} ({seed_of[p]})"
base = st.context.url.split('?', 1)[0] if getattr(st, 'context', None) is not None and getattr(st.context, 'url', None) else ''
group_link = f"{base}?g={code}"

# ---- school-color badges (team_colors.csv; teams not listed get a stable fallback color)
import re as _re, hashlib as _hl
def _key(s): return _re.sub(r'[^a-z0-9&]', '', s.lower().replace('saint', 'st').replace('state', 'st')).replace('stmarysca', 'stmarys')
@st.cache_data
def load_colors():
    p = os.path.join(HERE, 'team_colors.csv')
    if not os.path.exists(p): return {}
    c = pd.read_csv(p); return {_key(t): (a, x, y) for t, a, x, y in zip(c.Team, c.Abbr, c.Primary, c.Secondary)}
COLORS = load_colors()
_FALLBACK = ['#2B4C7E', '#7A2E3A', '#2E6B4F', '#6B4E9B', '#8A5A1F', '#1F6E7A', '#5A5A5A', '#8C2D5C']
def colors_of(p):
    t = team_of[p]; hit = COLORS.get(_key(t))
    if hit: return hit
    words = _re.sub(r'[^A-Za-z ]', '', t).split()
    abbr = (''.join(w[0] for w in words) if len(words) > 1 else t[:4]).upper()[:4]
    return abbr, _FALLBACK[int(_hl.md5(t.encode()).hexdigest(), 16) % len(_FALLBACK)], '#FFFFFF'
def _ink(hexcol):
    h = hexcol.lstrip('#'); r, g, b_ = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return '#111111' if (0.299 * r + 0.587 * g + 0.114 * b_) > 160 else '#FFFFFF'
@st.cache_data
def load_logos():
    p = os.path.join(HERE, 'team_logos.csv')
    if not os.path.exists(p): return {}
    c = pd.read_csv(p); return {t: str(u) for t, u in zip(c.Team, c.Logo) if isinstance(u, str) and u.startswith('https://')}
LOGOS = load_logos()
@st.cache_data
def load_espn_ids():
    p = os.path.join(HERE, 'team_logos.csv')
    if not os.path.exists(p): return {}
    c = pd.read_csv(p, dtype={'ESPN_ID': str}); return {t: str(i) for t, i in zip(c.Team, c.ESPN_ID) if isinstance(i, str) and i.isdigit()}
def badge(p):
    abbr, pri, sec = colors_of(p)
    url = LOGOS.get(team_of[p])
    if url:   # logo on a small tile; the tile keeps the school color as a frame
        # background image: if the link ever breaks it shows a plain tile instead of a broken-image icon
        return f'<span class="bp-logo" title="{esc(str(abbr), quote=True)}" style="border-color:{pri};background-image:url(&quot;{esc(url, quote=True)}&quot;)"></span>'
    return f'<span class="bp-badge" style="background:{pri};color:{_ink(pri)};border-color:{sec}">{esc(str(abbr))}</span>'
def team_html(p):
    return f'<span class="bp-seed">{seed_of[p]}</span>{badge(p)}<span class="bp-team-name">{esc(team_of[p])}</span>'

def contestants(b, g):
    a, c = E.children(g)
    if E.GAME_ROUND[g] > 0: a, c = b[a], b[c]
    return int(a), int(c)

def is_upset(b, g):
    a, c = contestants(b, g); loser = c if b[g] == a else a
    return seed_of[b[g]] > seed_of[loser]

def set_brackets(k): return np.where(owner == k - 1)[0]

# ---- bracket names to type on ESPN, e.g. "Williams 2-7" = set 2, bracket 7
SHORT = (re.sub(r'[^A-Za-z0-9]', '', grp['name'].split()[0]) if grp['name'].split() else '')[:12] or 'Group'
def bname(k, j): return f"{SHORT} {k}-{j}"
JNUM = np.zeros(len(B), int)
for _k in range(1, S['people'] + 1):
    for _j, _i in enumerate(set_brackets(_k), 1): JNUM[_i] = _j
def bname_i(i): return bname(owner[i] + 1, JNUM[i])

# ---- live results (ESPN scoreboard + fields/<year>_results.csv); refreshed every 3 minutes
@st.cache_data(ttl=180, show_spinner=False)
def espn_games(year, today):
    yc = YEARS.get(str(year), {})
    if not (yc.get('first_day') and yc.get('last_day')): return []
    d0 = dt.date.fromisoformat(yc['first_day']); d1 = min(dt.date.fromisoformat(yc['last_day']), dt.date.fromisoformat(today))
    if d1 < d0: return []
    days = [(d0 + dt.timedelta(i)).strftime('%Y%m%d') for i in range((d1 - d0).days + 1)]
    with ThreadPoolExecutor(8) as ex: lists = list(ex.map(T.fetch_day, days))
    return [g for L in lists for g in L]

def load_results():
    pos = {t: i for i, t in enumerate(team_of)}
    ids = {i: pos[t] for t, i in load_espn_ids().items() if t in pos}
    pairs = T.pairs_from_espn(espn_games(S['field'], dt.datetime.now(CT).date().isoformat()), ids)
    bad, f = [], os.path.join(HERE, 'fields', S['field'] + '_results.csv')
    if os.path.exists(f):
        p, bad = T.pairs_from_file(pd.read_csv(f), pos); pairs.update(p)
    return T.resolve(pairs), bad
RES, RES_BAD = load_results()
TRACKING = bool((RES >= 0).any())
if TRACKING:
    SCORE, BEST, ALIVE = T.standings(B, RES)
    OUT = T.eliminated(RES)

def champion_mix(idx):
    vals, cnt = np.unique(B[idx, 62], return_counts=True); rows = []
    for p, c in sorted(zip(vals, cnt), key=lambda x: (-x[1], team_of[x[0]])):
        rows.append(f'<div class="bp-mix-row"><div class="bp-mix-team">{team_html(p)}</div>'
                    f'<div class="bp-mix-track"><div class="bp-mix-bar" style="width:{100*c/len(idx):.1f}%"></div></div>'
                    f'<div class="bp-mix-count">{c}</div></div>')
    return '<div class="bp-mix">' + ''.join(rows) + '</div>'

def long_rows(person, n, b, k=None):
    return [{'Person': person, 'Bracket': n, 'ESPN name': bname(k, n) if k else '', 'Round': ADVANCES_TO[E.GAME_ROUND[g]],
             'Region': region_name[E.REGIONS[b[g] // 16]] if E.GAME_ROUND[g] < 4 else 'Final Four',
             'Game': g + 1, 'Pick': label(b[g]), 'Upset': is_upset(b, g)} for g in range(63)]

# ================================================================== GROUP PAGE: claim a set
if not set_view:
    claimed = sum(1 for s in grp['sets'].values() if s['claimed_by'])
    hero(f"{S['field']} March Madness", grp['name'],
         f"{S['people']} sets of {S['per']} brackets, built together to go for {goal_text(S)}. Claim yours below.")
    left = [(grp['sets'][str(k)]['claimed_by'], len(set_brackets(k)) - len(grp['sets'][str(k)]['entered']), k)
            for k in range(1, S['people'] + 1)]
    todo = [f"{esc(nm)} ({n} left)" if nm else f"Set {k} (not claimed)" for nm, n, k in left if not nm or n > 0]
    countdown(S['field'], ("<br>Still to finish: " + ", ".join(todo)) if todo else "<br>✅ Everyone's done!")
    if TRACKING:
        played = int((RES >= 0).sum())
        if RES[62] >= 0: head = f"Final · {esc(team_of[RES[62]])} won it all"
        else: head = f"Live tracker · {played} of 63 games played"
        order = np.lexsort((-BEST, -SCORE))
        rows = []
        for rank, i in enumerate(order[:5], 1):
            ch = int(B[i, 62])
            rows.append(f'<div class="bp-lb-row"><div class="bp-lb-rank">{rank}</div>'
                        f'<div class="bp-lb-who"><div class="bp-lb-name">{esc(grp["sets"][str(owner[i] + 1)]["claimed_by"] or f"Set {owner[i] + 1}")}'
                        f' · {esc(bname_i(i))}</div><div class="bp-small{"" if ALIVE[i] else " bp-out"}">🏆 {esc(team_of[ch])}{"" if ALIVE[i] else " (out)"}</div></div>'
                        f'<div class="bp-lb-pts"><strong>{SCORE[i]:,}</strong><span>max {BEST[i]:,}</span></div></div>')
        people_rows = []
        for k in range(1, S['people'] + 1):
            idx = set_brackets(k)
            people_rows.append({'Person': grp['sets'][str(k)]['claimed_by'] or f"Set {k}", 'Best score': int(SCORE[idx].max()),
                                'Best possible': int(BEST[idx].max()), 'Champs alive': f"{int(ALIVE[idx].sum())} of {len(idx)}"})
        with st.container(border=True):
            st.markdown(f'<div class="bp-label">{head}</div><div class="bp-lb">' + ''.join(rows) + '</div>', unsafe_allow_html=True)
            st.dataframe(pd.DataFrame(people_rows).sort_values('Best score', ascending=False), hide_index=True, width="stretch")
            st.caption("Points use ESPN scoring (10-20-40-80-160-320). Max = best score still possible. Scores update every few minutes.")
            if RES_BAD: st.caption("Couldn't match these results: " + "; ".join(RES_BAD))
    st.markdown(f'<div class="bp-share"><div class="bp-label">Group code</div><div class="bp-code">{esc(code)}</div>'
                f'<div class="bp-small">Copy this invite and paste it in your group chat (copy icon on the right).</div></div>',
                unsafe_allow_html=True)
    invite = (f"Join our March Madness brackets 🏀\n{group_link if base else 'Open Bracket Playbook'}\nGroup code: {code}\n"
              f"Claim a set with your name, then copy the picks into ESPN.")
    st.code(invite, language=None, wrap_lines=True)
    st.markdown(f"#### Sets · {claimed} of {S['people']} claimed")
    for k in range(1, S['people'] + 1):
        s = grp['sets'][str(k)]; mine = set_brackets(k); n_done = len(s['entered'])
        with st.container(border=True):
            champs = ", ".join(f"{team_of[p]} ×{c}" for p, c in sorted(zip(*np.unique(B[mine, 62], return_counts=True)), key=lambda x: -x[1])[:3])
            if s['claimed_by']:
                done = n_done == len(mine)
                st.markdown(f'<div class="bp-set"><div><div class="bp-set-title">Set {k} · {esc(s["claimed_by"])}</div>'
                            f'<div class="bp-small">{"✅ All entered" if done else f"{n_done} of {len(mine)} entered"} · Top champions: {esc(champs)}</div></div></div>',
                            unsafe_allow_html=True)
                st.progress(n_done / len(mine))
                if st.button(f"Open set {k}", key=f"open{k}", width="stretch", type="primary" if not done else "secondary"):
                    go(g=code, set=k)
            else:
                st.markdown(f'<div class="bp-set"><div><div class="bp-set-title">Set {k} · <span class="bp-open">Open</span></div>'
                            f'<div class="bp-small">{len(mine)} brackets · Top champions: {esc(champs)}</div></div></div>', unsafe_allow_html=True)
                c1, c2 = st.columns([3, 2], vertical_alignment="bottom")
                nm = c1.text_input("Your name", key=f"nm{k}", placeholder="Your name", label_visibility="collapsed")
                if c2.button("Claim", key=f"cl{k}", type="primary", width="stretch"):
                    if not nm.strip(): st.warning("Type your name first.")
                    elif G.claim(code, k, nm): go(g=code, set=k)
                    else: st.warning("Someone just claimed this set. Pick another one."); st.rerun()
    with st.expander("How good are these brackets?"):
        st.markdown(f"**{R['path'][-1]:.0%}** modeled chance that at least one of the group's {len(B)} brackets hits {goal_text(S)}, "
                    f"from {S['sims']:,} simulated tournaments (not a guarantee). Opponents are modeled from {R['pub_source']}.")
        st.markdown("**Champion picks across the group**"); st.markdown(champion_mix(np.arange(len(B))), unsafe_allow_html=True)
        adv = pd.DataFrame({'Team': [label(p) for p in range(64)], 'Model %': R['model_adv'][:, 5] * 100,
                            'Public %': R['pub_adv'][:, 5] * 100, 'Group brackets': np.bincount(B[:, 62], minlength=64)})
        st.dataframe(adv.sort_values('Model %', ascending=False).head(10).round(1), hide_index=True, width="stretch")
    with st.expander("Download everything"):
        rows = [r for k in range(1, S['people'] + 1) for n, i in enumerate(set_brackets(k), 1)
                for r in long_rows(grp['sets'][str(k)]['claimed_by'] or f"Set {k}", n, B[i], k)]
        st.download_button("Download all picks (CSV)", pd.DataFrame(rows).to_csv(index=False), f"{code}_all_picks.csv", "text/csv", width="stretch")
    if st.button("← Start a different group", width="stretch"): go()
    st.stop()

# ================================================================== SET PAGE: enter picks
try: k = int(set_view); s = grp['sets'][str(k)]
except (ValueError, KeyError): go(g=code)
mine = set_brackets(k); count = len(mine)
if st.button("← All sets"): go(g=code)
if not s['claimed_by']:
    hero(grp['name'], f"Set {k}", "This set isn't claimed yet. Add your name to claim it.")
    nm = st.text_input("Your name")
    if st.button("Claim this set", type="primary", width="stretch") and nm.strip():
        if G.claim(code, k, nm): st.rerun()
        else: st.warning("Someone just claimed this set."); st.rerun()
    st.stop()

owner_name = s['claimed_by']; entered = set(s['entered'])
hero(f"{grp['name']} · Set {k} · code {code}", f"{owner_name}'s brackets",
     f"{count} brackets. Open ESPN Tournament Challenge, make a new bracket, and tap the winners shown here, round by round.")
pct = len(entered) / count
st.markdown(f'<div class="bp-progress"><div class="bp-progress-head"><span>Entered on ESPN</span><strong>{len(entered)} / {count}</strong></div>'
            f'<div class="bp-progress-track"><div class="bp-progress-fill" style="width:{100*pct:.1f}%"></div></div></div>', unsafe_allow_html=True)
if len(entered) == count: st.success("All done! Every bracket in this set is entered. 🎉")

nav = st.session_state.setdefault(f"nav_{code}_{k}", {'n': next((j for j in range(1, count + 1) if j not in entered), 1), 'r': 0})
def pick_label(j):
    i = mine[j - 1]; pts = f" · {SCORE[i]:,} pts" if TRACKING else ""
    return f"{bname(k, j)} · 🏆 {label(B[i, 62])}{pts}" + ("  ✓ entered" if j in entered else "")
n = st.selectbox("Bracket", list(range(1, count + 1)), index=nav['n'] - 1, format_func=pick_label)
if n != nav['n']: nav.update(n=n, r=0)
b = B[mine[n - 1]]
STAT = T.pick_status(b, RES) if TRACKING else [''] * 63
final_opp = b[61] if b[60] == b[62] else b[60]
_cp = colors_of(b[62])
st.markdown(f'<div class="bp-champion" style="border-color:{_cp[1]};background:linear-gradient(115deg,{_cp[1]}55,#192333 70%)"><div class="bp-champion-main"><div class="bp-champion-label">Bracket {n} of {count} · Champion</div>'
            f'<div class="bp-champion-name">{team_html(b[62])}</div><div class="bp-champion-meta">Beats {esc(team_of[final_opp])} in the title game · '
            f'Final Four: {esc(", ".join(team_of[b[g]] for g in (56, 57, 58, 59)))}</div>'
            + (f'<div class="bp-champion-meta"><strong>{SCORE[mine[n-1]]:,} pts</strong> · max {BEST[mine[n-1]]:,} · '
               f'{"champion still alive" if ALIVE[mine[n-1]] else "champion is out"}</div>' if TRACKING else '')
            + f'<div class="bp-champion-meta">Name it on ESPN: <strong>{esc(bname(k, n))}</strong></div></div>'
            f'<div class="bp-status{" done" if n in entered else ""}">{"✓ Entered" if n in entered else ""}</div></div>', unsafe_allow_html=True)

tab_enter, tab_tree = st.tabs(["Enter picks", "See bracket"])
with tab_enter:
    r = nav['r']
    st.markdown(f'<div class="bp-steps">' + ''.join(
        f'<span class="bp-step{" on" if i == r else (" past" if i < r else "")}">{"Final" if i == 5 else ROUND_LABELS[i].replace("Round of ", "R")}</span>'
        for i in range(6)) + '</div>', unsafe_allow_html=True)
    games = list(range(E.ROUND_START[r], E.ROUND_START[r + 1]))
    parts = [f'<div class="bp-round-head"><strong>{ROUND_LABELS[r]}</strong><span>{len(games)} pick{"s" if len(games) > 1 else ""} · tap these winners</span></div>']
    last_region = None
    for num, g in enumerate(games, 1):
        reg = region_name[E.REGIONS[b[g] // 16]] if r < 4 else None
        if reg and reg != last_region:
            parts.append(f'<div class="bp-region-label">{esc(reg)}</div>'); last_region = reg
        a, c = contestants(b, g); w = int(b[g]); l = c if w == a else a; up = is_upset(b, g)
        stt = STAT[g]
        parts.append(f'<div class="bp-pick{" upset" if up else ""}{" " + stt if stt else ""}"><div class="bp-pick-name"><div class="bp-pick-winner">{team_html(w)}</div>'
                     f'<div class="bp-pick-loser">over ({seed_of[l]}) {esc(team_of[l])}</div></div>'
                     f'<div class="bp-pick-mark">{"✓" if stt == "hit" else "✗" if stt == "miss" else ("<small>UPSET</small>" if up else "✓")}</div></div>')
    st.markdown('<div class="bp-picklist">' + ''.join(parts) + '</div>', unsafe_allow_html=True)
    c1, c2 = st.columns(2)
    if r > 0 and c1.button("← Back", width="stretch"): nav['r'] = r - 1; st.rerun()
    if r < 5:
        if c2.button(f"Next: {ROUND_LABELS[r + 1]} →", type="primary", width="stretch"): nav['r'] = r + 1; st.rerun()
    else:
        if n not in entered:
            if c2.button("✓ Done, next bracket", type="primary", width="stretch"):
                G.set_entered(code, k, n, True)
                nxt = next((j for j in list(range(n + 1, count + 1)) + list(range(1, n)) if j not in entered | {n}), n)
                nav.update(n=nxt, r=0); st.rerun()
        else:
            if c2.button("Undo 'entered'", width="stretch"): G.set_entered(code, k, n, False); st.rerun()

with tab_tree:
    for i, s_ in enumerate(E.REGIONS):
        rows = []
        for rr in range(4):
            gs = list(range(E.ROUND_START[rr] + i * (8 >> rr), E.ROUND_START[rr] + (i + 1) * (8 >> rr)))
            rows.append(f'<div class="bp-tree-col"><div class="bp-label">{ADVANCES_TO[rr]}</div>' +
                        ''.join(f'<div class="bp-mini{" upset" if is_upset(b, g) else ""}{" " + STAT[g] if STAT[g] else ""}">{team_html(b[g])}</div>' for g in gs) + '</div>')
        st.markdown(f'<div class="bp-region-label">{esc(region_name[s_])}</div><div class="bp-tree-scroll"><div class="bp-tree-row">{"".join(rows)}</div></div>',
                    unsafe_allow_html=True)
    st.caption("Orange = upset pick." + (" Green = right, faded = wrong or team out." if TRACKING else "") + " Swipe sideways if a region doesn't fit.")

with st.expander("More: champion mix, download, give up this set"):
    st.markdown(champion_mix(mine), unsafe_allow_html=True)
    rows = [r_ for j, i in enumerate(mine, 1) for r_ in long_rows(owner_name, j, B[i], k)]
    st.download_button("Download my picks (CSV)", pd.DataFrame(rows).to_csv(index=False), f"{owner_name}_brackets.csv", "text/csv", width="stretch")
    if st.button(f"Release this set (not {owner_name}?)", width="stretch"):
        G.release(code, k); go(g=code)
