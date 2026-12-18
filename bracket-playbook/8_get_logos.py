"""Download ESPN's men's college basketball team list once and match logos to your
tournament field(s). Writes team_logos.csv (Team, ESPN_ID, Logo). The app shows a
logo for every team listed there and the school-color badge for everyone else.
Delete team_logos.csv to go back to badges only.

Run on your Mac (needs internet):   python3 8_get_logos.py
Run again after you add fields/2027.csv."""
import requests, pandas as pd, re, glob, os, sys

URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/teams?limit=500"
HERE = os.path.dirname(os.path.abspath(__file__))

# Names in our field files that ESPN spells differently (our name -> ESPN location)
ALIAS = {
    'connecticut': 'uconn', 'miamifl': 'miami', 'miamioh': 'miamioh', 'mississippi': 'olemiss',
    'liu': 'longislanduniversity', 'liubrooklyn': 'longislanduniversity', 'calbaptist': 'californiabaptist',
    'hawaii': 'hawaii', 'mcneesest': 'mcneese', 'neomaha': 'omaha', 'siue': 'siuedwardsville',
    'mtstmarys': 'mountstmarys', 'stmarysca': 'stmarys', 'uncwilmington': 'uncwilmington',
    'ncstate': 'ncstate', 'northcarolinast': 'ncstate', 'prairieviewa&m': 'prairieviewa&m',
    'queens': 'queensuniversity', 'texasa&mcorpuschris': 'texasa&mcorpuschristi', 'stjohns': 'stjohns',
    'americanuniv': 'americanuniversity', 'american': 'americanuniversity', 'ucsandiego': 'ucsandiego',
}

def key(s):
    s = s.lower().replace("'", "").replace('ʻ', '').replace('saint ', 'st ').replace('state', 'st')
    s = s.replace('(oh)', 'oh').replace('univ.', 'university')
    return re.sub(r'[^a-z0-9&]', '', s)

def main():
    print("Downloading ESPN team list...")
    r = requests.get(URL, timeout=30); r.raise_for_status()
    teams = r.json()['sports'][0]['leagues'][0]['teams']
    espn = {}
    for t in teams:
        t = t['team']
        logo = (t.get('logos') or [{}])[0].get('href') or f"https://a.espncdn.com/i/teamlogos/ncaa/500/{t['id']}.png"
        for name in (t.get('location', ''), t.get('shortDisplayName', ''), t.get('nickname', '')):
            if name: espn.setdefault(key(name), (t['id'], logo, t.get('displayName', '')))
    print(f"  {len(teams)} ESPN teams")

    ours = sorted({n for f in glob.glob(os.path.join(HERE, 'fields', '*.csv'))
                   if 'TEMPLATE' not in f and not f.endswith('_public.csv')
                   for n in pd.read_csv(f).Team.dropna()})
    rows, missing = [], []
    for name in ours:
        k = key(name); hit = espn.get(ALIAS.get(k, k)) or espn.get(k)
        if hit: rows.append({'Team': name, 'ESPN_ID': hit[0], 'Logo': hit[1], 'ESPN_name': hit[2]})
        else: missing.append(name)
    pd.DataFrame(rows).to_csv(os.path.join(HERE, 'team_logos.csv'), index=False)
    print(f"Matched {len(rows)} of {len(ours)} teams -> team_logos.csv")
    if missing:
        print("No logo found (these keep their color badge):", ", ".join(missing))
        print("To fix one, add a line to team_logos.csv: Team,ESPN_ID,Logo,ESPN_name")
    print("Check a few matches by eye:")
    for r_ in rows[:8]: print(f"  {r_['Team']:<20} -> {r_['ESPN_name']}")

if __name__ == '__main__':
    try: main()
    except requests.RequestException as e: sys.exit(f"Couldn't reach ESPN ({e}). Check your internet and try again.")
