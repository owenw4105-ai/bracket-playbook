"""Saves groups, set claims and entry progress.

Two places it can save, picked automatically:
- Google Sheet (when the app has [gsheet] and [gcp_service_account] in its Streamlit
  secrets). Use this when the app is online: it survives restarts.
- A JSON file per group in the groups/ folder (default; fine on your own Mac)."""
import json, os, re, secrets, time, tempfile

DIR = os.environ.get('BP_GROUPS_DIR', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'groups'))

def clean_code(code):
    return re.sub(r'[^a-z0-9-]', '', str(code).lower())[:40]

# ------------------------------------------------------------------ backends
class FileStore:
    name = "file"
    def __init__(self): os.makedirs(DIR, exist_ok=True)
    def _p(self, code): return os.path.join(DIR, clean_code(code) + '.json')
    def exists(self, code): return os.path.exists(self._p(code))
    def read(self, code):
        p = self._p(code)
        if not clean_code(code) or not os.path.exists(p): return None
        with open(p) as f: return json.load(f)
    def write(self, code, data):
        fd, tmp = tempfile.mkstemp(dir=DIR, suffix='.tmp')
        with os.fdopen(fd, 'w') as f: json.dump(data, f, indent=1)
        os.replace(tmp, self._p(code))
    def locked(self, code, fn):
        import fcntl
        with open(self._p(code) + '.lock', 'w') as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            data = self.read(code); out = fn(data); self.write(code, data); return out

class SheetStore:
    """One row per group in a worksheet named 'groups': code | data (JSON) | updated."""
    name = "google sheet"
    def __init__(self, creds, url):
        import gspread
        gc = gspread.service_account_from_dict(dict(creds))
        sh = gc.open_by_url(url)
        try: self.ws = sh.worksheet('groups')
        except gspread.WorksheetNotFound:
            self.ws = sh.add_worksheet('groups', rows=200, cols=3); self.ws.append_row(['code', 'data', 'updated'])
    def _row(self, code):
        codes = self.ws.col_values(1)
        return codes.index(code) + 1 if code in codes else None
    def exists(self, code): return self._row(clean_code(code)) is not None
    def read(self, code):
        r = self._row(clean_code(code))
        return json.loads(self.ws.cell(r, 2).value) if r else None
    def write(self, code, data):
        code = clean_code(code); r = self._row(code); vals = [code, json.dumps(data), time.strftime('%Y-%m-%d %H:%M')]
        if r: self.ws.update(range_name=f'A{r}:C{r}', values=[vals])
        else: self.ws.append_row(vals)
    def locked(self, code, fn):
        data = self.read(code); out = fn(data); self.write(code, data); return out   # reads fresh right before writing

_STORE = None
def store():
    global _STORE
    if _STORE is None:
        try:
            import streamlit as st
            sec = st.secrets
            if 'gsheet' in sec and 'gcp_service_account' in sec:
                _STORE = SheetStore(sec['gcp_service_account'], sec['gsheet']['url'])
        except Exception as e:      # no secrets file, or sheet not reachable -> local files
            if os.environ.get('BP_DEBUG'): print('sheet store unavailable:', e)
        if _STORE is None: _STORE = FileStore()
    return _STORE

# ------------------------------------------------------------------ API used by the app
def create(name, settings):
    s = store()
    slug = re.sub(r'[^a-z0-9]', '', name.lower().split()[0] if name.split() else '')[:12] or 'group'
    while True:
        code = f"{slug}-{secrets.token_hex(2)}"
        if not s.exists(code): break
    data = {'code': code, 'name': name.strip()[:40] or 'My group', 'created': time.time(), 'settings': settings,
            'sets': {str(k): {'claimed_by': None, 'entered': []} for k in range(1, settings['people'] + 1)}}
    s.write(code, data)
    return code

def load(code): return store().read(code)

def update(code, fn): return store().locked(code, fn)

def claim(code, k, name):
    def f(d):
        s = d['sets'][str(k)]
        if s['claimed_by']: return False
        s['claimed_by'] = name.strip()[:30]; return True
    return update(code, f)

def release(code, k):
    def f(d): d['sets'][str(k)]['claimed_by'] = None
    update(code, f)

def set_entered(code, k, n, done):
    def f(d):
        e = set(d['sets'][str(k)]['entered'])
        e.add(n) if done else e.discard(n)
        d['sets'][str(k)]['entered'] = sorted(e)
    update(code, f)
