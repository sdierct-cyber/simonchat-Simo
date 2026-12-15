"""Grouped release check for an isolated review checkout; no production credentials.
Run in a disposable CI job, not the production Render shell.
--offline-only excludes the dependency-complete Flask integration cases.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parent
OFFLINE=(
    'test_simo_checkout_guard858','test_simo_commercial_activation',
    'test_simo_billing_binding903','test_simo_family_release903','test_simo_family_live904',
    'test_simo_customer_navigation903',
    'test_simo_identity863','test_simo_identity864','test_simo_security_browser_contact',
    'test_simo_browser_lifecycle904','test_simo_billing_refresh904',
)


def child(kind):
    # Refuse even a caught network attempt. The actual tests use mock providers.
    attempts=[]
    def block(event,args):
        if event in {'socket.connect','socket.getaddrinfo','socket.gethostbyname',
                     'socket.gethostbyaddr','socket.sendto','socket.sendmsg'}:
            attempts.append(event)
            raise RuntimeError('Network blocked during release preflight')
    sys.addaudithook(block)
    if kind=='startup':
        import dotenv
        dotenv.load_dotenv=lambda *a,**kw:False
        import app as main
        main.app.testing=True
        client=main.app.test_client()
        url='https://simonchat.ai'
        def expect(response, expected):
            if response.status_code not in expected:
                raise AssertionError('Unexpected status: '+str(response.status_code))
        expect(client.get('/',base_url=url),{200})
        for endpoint in ('/simo-security','/simo-security/identity','/simo-security/vpn',
                         '/simo-family-guardian821','/api/simo-security/identity/status',
                         '/api/simo-security/family820/guardian'):
            expect(client.get(endpoint,base_url=url),{403,404})
        expect(client.post('/api/simo-security/billing/checkout',base_url=url,json={'plan':'monthly'}),{403,404,503})
        expect(client.post('/api/simo-security/billing/webhook',base_url=url,data=b'{}'),{400,403,404,503})
        # A fresh synthetic account exercises the actual customer page and Jinja context.
        # No real OAuth claims, payment, provider or protected device is involved.
        os.environ['SIMO_SECURITY_CUSTOMER_ENABLED']='true'
        email='release-check@example.invalid'; subject='release-test-subject'
        main.upsert_user(email=email,name='Release Check',google_sub=subject,auth_provider='google')
        with client.session_transaction(base_url=url) as session:
            session.update(user_email=email,user_name='Release Check',google_sub=subject,verified_google_sub=subject)
        expect(client.get('/simo-security',base_url=url),{200})
        for endpoint in ('/simo-security/identity','/simo-security/vpn','/simo-family-guardian821'):
            expect(client.get(endpoint,base_url=url),{403,404})
        expect(client.post('/api/simo-security/billing/checkout',base_url=url,json={'plan':'monthly'}),{403,404,503})
        ok=True
        print('PASS: isolated application startup and customer-route checks')
    else:
        modules=['simo_vpn879.'+p.stem for p in sorted((ROOT/'simo_vpn879').glob('test_*.py'))]+list(OFFLINE)
        if kind=='full':modules.extend(('test_simo_identity865','test_simo_browser_routes904','test_simo_billing_refresh_routes904'))
        suite=unittest.defaultTestLoader.loadTestsFromNames(modules)
        result=unittest.TextTestRunner(verbosity=2).run(suite)
        ok=result.wasSuccessful() and not result.skipped and result.testsRun>0
    if attempts:
        print('FAIL: unexpected network attempt during test run')
        return 1
    return 0 if ok else 1


def run(offline):
    # Run in a disposable copy with an allowlisted environment, not in a live checkout.
    # The workflow checks out source without secrets and this uses only temporary state.
    with tempfile.TemporaryDirectory(prefix='simo-release903-') as tmp:
        home=Path(tmp)
        env={k:os.environ[k] for k in ('PATH','LANG','LC_ALL','SYSTEMROOT','WINDIR') if k in os.environ}
        env.update(HOME=tmp, TMPDIR=tmp, TEMP=tmp, TMP=tmp, PYTHONNOUSERSITE='1',
                   PYTHONDONTWRITEBYTECODE='1',DB_PATH=str(home/'test.db'),
                   UPLOAD_DIR=str(home/'uploads'),PUBLISHED_DIR=str(home/'published'),
                   GENERATED_IMAGE_DIR=str(home/'generated'),FLASK_SECRET_KEY='isolated-release-fixture',
                   SIMO_SECURITY_CUSTOMER_ENABLED='false',SIMO_SECURITY_BILLING_ENABLED='false',
                   SIMO_SECURITY_BILLING_PUBLIC_ENABLED='false',SIMO_VPN_PAID880='false',
                   SIMO_VPN_CONNECT879='false',SIMO_IDENTITY_SCHEDULE865='false',
                   SIMO_FAMILY_CLOUD_PILOT='false',PYTHON_DOTENV_DISABLED='1')
        for stage in (('offline',) if offline else ('full','startup')):
            result=subprocess.run([sys.executable,'-B',str(Path(__file__).resolve()),'--child',stage],
                                  cwd=ROOT,env=env,timeout=300,check=False)
            if result.returncode:return result.returncode
    print('PASS: grouped '+('offline checks only' if offline else 'server preflight')+'; live protection and financial approval remain separate.')
    return 0

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--offline-only',action='store_true')
    p.add_argument('--child',choices=('offline','full','startup'),help=argparse.SUPPRESS)
    args=p.parse_args()
    if args.child:
        # Internal child only; require isolated state, reject real credentials.
        home=Path(os.environ.get('HOME',''))
        if (not home.name.startswith('simo-release903-') or os.environ.get('DB_PATH')!=str(home/'test.db')
            or os.environ.get('SIMO_SECURITY_BILLING_ENABLED')!='false' or os.environ.get('SIMO_VPN_PAID880')!='false'
            or os.environ.get('SIMO_IDENTITY_SCHEDULE865')!='false'):
            p.error('isolated subprocess required')
        raise SystemExit(child(args.child))
    raise SystemExit(run(args.offline_only))
