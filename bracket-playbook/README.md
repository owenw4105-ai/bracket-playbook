# Bracket Playbook (online copy)
This folder is exactly what goes on GitHub for Streamlit Community Cloud.
- Run `python3 8_get_logos.py` in this folder once (adds team_logos.csv), and again after adding fields/2027.csv.
- Never upload `.streamlit/secrets.toml` (it's in .gitignore). Secrets go in the Streamlit Cloud app settings.
- To update the live app: change files here and upload them to the GitHub repo; the app redeploys by itself.
