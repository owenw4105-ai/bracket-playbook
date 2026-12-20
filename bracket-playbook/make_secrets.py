"""Turns your Google key file + sheet link into the text for Streamlit's Secrets box.
Run on your Mac:  python3 make_secrets.py ~/Downloads/YOUR-KEY.json "SHEET LINK"
It copies the result to your clipboard. Paste it in Streamlit: your app -> Settings -> Secrets.
Never paste it into a chat or upload the key file to GitHub."""
import json, sys, subprocess
if len(sys.argv) != 3: sys.exit('Usage: python3 make_secrets.py KEY.json "SHEET LINK"')
key = json.load(open(sys.argv[1]))
lines = ['[gsheet]', f'url = {json.dumps(sys.argv[2].strip())}', '', '[gcp_service_account]']
lines += [f'{k} = {json.dumps(v)}' for k, v in key.items()]
text = '\n'.join(lines) + '\n'
try:
    subprocess.run(['pbcopy'], input=text.encode(), check=True)
    print('✅ Copied to your clipboard. Now paste it into Streamlit -> Settings -> Secrets and click Save.')
except Exception:
    print(text)
print('Robot email to share your Google Sheet with (as Editor):', key.get('client_email'))
