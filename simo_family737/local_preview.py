"""Opt-in loopback only. No identity claims or provider requests here."""
import os,re

def local_request(request):
    return (os.getenv('SIMO_FAMILY737_LOCAL')=='true' and request.host=='127.0.0.1:5000' and request.remote_addr=='127.0.0.1' and not any(k in request.headers for k in ('Forwarded','X-Forwarded-For','X-Forwarded-Host','X-Forwarded-Proto')))

def frame_source(request):
    if not local_request(request): return ''
    extension=os.getenv('SIMO_SECURITY_LOCAL_DASHBOARD_EXTENSION_ID','')
    return 'chrome-extension://'+extension if re.fullmatch('[a-p]{32}',extension) else ''
