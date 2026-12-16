"""Explicit Render shell setup. Never replace or migrate an existing database."""
import os
from pathlib import Path
from simo_family_cloud820 import cloud_factory, provision, OWNER_MODE, cloud_mode

def main():
    path=Path('/var/data/family911-owner/simo-family-guardians-lab.db')
    if cloud_mode()!=OWNER_MODE or os.getenv('SIMO_FAMILY_CLOUD_DB')!=str(path):
        raise SystemExit('Check owner mode and the dedicated database path.')
    os.umask(0o077)
    path.parent.mkdir(mode=0o700,exist_ok=True)
    if not path.exists():
        provision(path,live=True,owner_test=True)
    cloud_factory(path,lambda email: None)
    print('Owner test configuration and database ready. Pairing and enforcement unverified.')
if __name__=='__main__':main()
