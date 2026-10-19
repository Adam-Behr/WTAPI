"""Quick check that your .env login works: prints the next few services and song count.

    python tools/check_login.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv

from worshiptools import WorshipToolsClient

load_dotenv()
wt = WorshipToolsClient(os.environ["WORSHIPTOOLS_EMAIL"], os.environ["WORSHIPTOOLS_PASSWORD"], os.environ["WORSHIPTOOLS_ACCOUNT_ID"])
wt.login()
print("Login OK")
types = wt.service_types()
print(f"Service types: {', '.join(types.values()) or '(none)'}")
for s in wt.services(limit=5):
    print(f"  {s.get('times')}  {s.get('name')}  [{types.get(str(s.get('type')), s.get('type'))}]")
print(f"Songs in library: {len(wt.songs())}")
