"""Owner-side bounded enforcement cycle. No scheduler or live calls on import.
Use a single trusted owner worker; do not expose as a customer endpoint.
"""
import subprocess
from .gateway import reconcile

def cycle(service, mappings, interface, *, dedicated=False, apply=False, runner=subprocess.run, now=None):
    # Validate interface and inspect gateway before making billing requests or revocations.
    try:
        reconcile(service.p, interface, dedicated=dedicated, runner=runner)
    except Exception:
        return {'state':'degraded','stage':'gateway_preflight','gateway_verified':False}
    try:
        review=service.review(mappings, now=now, apply=apply)
    except Exception:
        return {'state':'degraded','stage':'entitlement_review','gateway_verified':False}
    try:
        gateway=reconcile(service.p, interface, dedicated=dedicated, apply=apply, runner=runner)
    except Exception:
        return {'state':'degraded','stage':'gateway_reconcile','gateway_verified':False,'revoked':review['revoked']}
    return {'state':'cycle_completed' if apply else 'preview','gateway_verified':apply,'checked':review['checked'],'denied':review['denied'],'revoked':review['revoked'],'removed':gateway['remove'],'updated':gateway['update']}
