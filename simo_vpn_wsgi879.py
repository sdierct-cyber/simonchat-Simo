"""Optional Render entrypoint: preserve existing app and attach private meter receiver."""
from app import app
import os
if os.getenv('SIMO_VPN_CONNECT879','').lower()=='true':
    try:
        from simo_vpn879.deploy879 import attach
        attach(app)
    except Exception:
        print('SIMO VPN 879: dependencies unavailable; existing application unchanged; paid traffic HOLD',flush=True)
