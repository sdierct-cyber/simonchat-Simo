"""Prepare a complete app.py for owner review. No uploads, deployment, or live changes."""
import ast
import hashlib
import os
from pathlib import Path
import sys
import urllib.request

SOURCE_URL = 'https://raw.githubusercontent.com/sdierct-cyber/simonchat-Simo/simo-security-release-review/app.py'
EXPECTED_SHA = '54aeabc79eb8302b7591c118117b618cde58e4b1'
HELPER_ANCHOR = 'def simo_full_feature_inventory_reply() -> str:\n'
ROUTE_ANCHOR = '        elif simo_is_full_feature_inventory_request(user_message):\n'
HELPER = '''def _simo_identity_question827(message):
    """Narrow factual product questions only; do not hijack writing or general chat."""
    if not isinstance(message, str) or len(message) > 240:
        return False
    text = ' '.join(message.casefold().strip().split()).rstrip('?.!').strip()
    return bool(re.fullmatch(
        r'(?:what|which) (?:identity protection|identity monitoring|identity protection features) '
        r'does simo(?: security)? (?:provide|offer|have|include|support)'
        r'|does simo(?: security)? (?:provide|offer|have|include|support) '
        r'(?:identity protection|identity monitoring|automatic identity monitoring|dark web monitoring|dark-web monitoring)'
        r'|(?:what is|tell me about|explain) simo(?: security)? identity protection'
        r'|is (?:identity monitoring|automatic identity monitoring|identity protection) '
        r'(?:active|enabled|available) (?:in|on|with) simo(?: security)?'
        r'|does simo(?: security)? (?:monitor my identity|monitor my email|monitor the dark web|check for exposed passwords)'
        r'|how does simo(?: security)? (?:protect my identity|handle identity protection)',
        text))


'''
ROUTE = '''        elif (not has_image and not builder_request
              and _simo_identity_question827(user_message)):
            # Factual product status comes from the maintained registry, never
            # an unverified model inference or an account-specific disclosure.
            if env_bool("SIMO_SECURITY_CUSTOMER_ENABLED", False):
                from simo_security_registry827 import answer as _identity_answer827
                assistant_text = _identity_answer827("identity", {}, {}) + (
                    "\\n\\nOpen the [SIMO Security Center](https://simonchat.ai/simo-security) "
                    "for the optional free external password exposure checker. "
                    "Never share passwords in chat."
                )
            else:
                assistant_text = (
                    "SIMO's customer Security Center is not enabled on this server. "
                    "Live identity monitoring is not established. Never share passwords in chat."
                )

'''


def blob_sha(data):
    return hashlib.sha1(f'blob {len(data)}\0'.encode('ascii') + data).hexdigest()


def patch_source(source):
    if source.count(HELPER_ANCHOR) != 1 or source.count(ROUTE_ANCHOR) != 1:
        raise ValueError('Expected unique integration points not found; no replacement produced.')
    if '_simo_identity_question827' in source:
        raise ValueError('Identity routing already present; no duplicate patch produced.')
    return source.replace(HELPER_ANCHOR, HELPER + HELPER_ANCHOR, 1).replace(ROUTE_ANCHOR, ROUTE + ROUTE_ANCHOR, 1)


def self_test():
    import re
    namespace = {'re': re}
    exec(compile(HELPER, '<identity classifier>', 'exec'), namespace)
    classify = namespace['_simo_identity_question827']
    positives = [
        'What identity protection does SIMO Security provide?',
        'What identity monitoring does Simo offer?',
        'Does Simo Security have identity monitoring?',
        'Does Simo Security support dark-web monitoring?',
        'Tell me about Simo Security identity protection.',
        'Is identity monitoring active in SIMO Security?',
        'Does SIMO monitor my email?',
        'How does Simo Security protect my identity?',
        '  WHAT   IDENTITY PROTECTION DOES SIMO SECURITY PROVIDE?!  ',
    ]
    negatives = [
        'Write a post about SIMO Security identity protection.',
        'Build a website for identity protection',
        'What is identity protection?',
        'What identity protection does another service provide?',
        'Explain identity theft',
        'What features does SIMO have?',
        'Translate: What identity protection does SIMO Security provide?',
        'What identity protection does SIMO Security provide? Also write a poem.',
        '', None, 'a' * 241,
    ]
    assert all(classify(x) for x in positives)
    assert not any(classify(x) for x in negatives)
    fixture = ('import re\n\n' + HELPER_ANCHOR + '    return "inventory"\n\n'
               'def chat(user_message, has_image, builder_request):\n'
               '    if True:\n        if False:\n            assistant_text = "other"\n'
               + ROUTE_ANCHOR + '            assistant_text = "inventory"\n'
               '        else:\n            assistant_text = "model"\n'
               '    return assistant_text\n')
    patched = patch_source(fixture)
    compile(patched, '<routing fixture>', 'exec')
    assert patched.replace(HELPER, '', 1).replace(ROUTE, '', 1) == fixture
    print(f'PASS: {len(positives) + len(negatives)} intent cases and exact-preservation syntax fixture.')


def main():
    self_test()
    if len(sys.argv) > 2:
        raise ValueError('Optional argument: path to the original downloaded app.py')
    if len(sys.argv) == 2:
        data = Path(sys.argv[1]).read_bytes()
    else:
        print('Retrieving the existing app.py from the release branch (read-only)...')
        req = urllib.request.Request(SOURCE_URL, headers={'User-Agent': 'SimoOwnerReview/1.0'})
        with urllib.request.urlopen(req, timeout=30) as response:
            data = response.read(2_000_001)
    if blob_sha(data) != EXPECTED_SHA:
        raise ValueError('The source differs from the reviewed GitHub blob. No replacement written.')
    source = data.decode('utf-8')
    patched = patch_source(source)
    if patched.replace(HELPER, '', 1).replace(ROUTE, '', 1) != source:
        raise ValueError('Unexpected source differences; no replacement written.')
    ast.parse(patched, filename='app.py')
    compile(patched, 'app.py', 'exec')
    drive = Path('D:/') if os.name == 'nt' and Path('D:/').is_dir() else Path.home()
    target = drive / 'Simo-Identity-Chat-Fix' / 'GitHub-Upload' / 'app.py'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(patched.encode('utf-8'))
    print('PASS: Original GitHub blob verified; complete replacement compiled.')
    print('UPLOAD THIS FILE ONLY:', target)
    print('No server, billing, device, or production configuration changes made.')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('STOP: ' + str(exc))
        print('No new replacement was generated if validation failed.')
        raise SystemExit(1)
