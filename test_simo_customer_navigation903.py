"""Render the actual customer template with synthetic server-created contexts."""
import unittest
from pathlib import Path
from html.parser import HTMLParser
from jinja2 import Environment, FileSystemLoader, select_autoescape
from simo_security_registry827 import snapshot

class Links(HTMLParser):
    def __init__(self, html):
        super().__init__(); self.links=[]; self.feed(html)
    def handle_starttag(self, tag, attrs):
        if tag=='a': self.links.append(dict(attrs).get('href'))

class CustomerNavigation(unittest.TestCase):
    def render(self, identity):
        env=Environment(loader=FileSystemLoader(Path(__file__).parent/'templates'),autoescape=select_autoescape(('html',)))
        return env.get_template('simo_security_customer.html').render(
            suite827=snapshot({}, {}, identity),identity838=identity,
            billing816_enabled=False, family823_visible=False, auto781_enabled=False,
            vpn884_setup_available=False,local_family=False)

    def test_identity_tile_when_disabled(self):
        html=self.render({'state':'disabled'})
        self.assertIn('Identity protection',html)
        self.assertIn('Public monitoring not activated',html)
        self.assertNotIn('/simo-security/identity',Links(html).links)

    def test_enrollment_link(self):
        html=self.render({'state':'not_enrolled','setup_available':True,'can_enroll':True})
        self.assertIn('/simo-security/identity',Links(html).links)
        self.assertIn('not enrolled',html)

    def test_withdrawal_link_when_unavailable(self):
        html=self.render({'state':'unavailable','setup_available':True,'can_withdraw':True})
        self.assertIn('/simo-security/identity',Links(html).links)
        self.assertIn('Private pilot — unavailable',html)
        self.assertNotIn('Activate email monitoring',html)

    def test_private_pilot_result_visible(self):
        html=self.render({'state':'exposed','count':2,'setup_available':True})
        self.assertIn('/simo-security/identity',Links(html).links)
        self.assertIn('breach records found',html)
        self.assertNotIn('Public monitoring activated',html)

    def test_existing_features_preserved(self):
        html=self.render({'state':'disabled'})
        for text in ('Manual scam and link checks','Automatic browser warnings','Family Shield','VPN','Antivirus'):
            self.assertIn(text,html)
        for path in ('#u-tools','#u-account','#u-family'):
            self.assertIn(path,Links(html).links)

if __name__=='__main__':unittest.main()
