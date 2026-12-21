"""Validate the production connector boundary without sending network requests."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from desktop_plugin import PLUGIN, Stop, options
from desktop_plugin.guildworks_wake import connector

ORIGIN = 'https://app.guildworks.io'
PIN = 'oa_AbC-01_x'
ROUTE = 'agent:main:local:dm:desktop-fixture'


class DesktopConnectorTest(unittest.TestCase):
    def config(self, url, *, pin=PIN, **overrides):
        return {
            'mcp_servers': {'guildworks': {
                'url': url, 'auth': 'oauth', 'oauth': {'scope': 'events:read events:subscribe'}, **overrides,
            }},
            'plugins': {'enabled': [PLUGIN], 'entries': {PLUGIN: {
                'allow_gateway_injection': True, 'session_key': ROUTE, 'agent_id': pin,
            }}},
        }

    def read_options(self, cfg, *, fixture=False):
        with patch('desktop_plugin.profile_config', return_value=cfg):
            return options(Path('/unused'), fixture)

    def test_supported_urls_are_passed_through_with_original_oauth(self):
        for path in ('/mcp', '/mcp/hermes', '/mcp/a', '/mcp/desktop-agent-1',
                     '/mcp/' + 'a' * 40, f'/mcp/agents/{PIN}'):
            url = ORIGIN + path
            with self.subTest(path=path):
                cfg = self.config(url)
                result = self.read_options(cfg)
                self.assertEqual(result, (url, {'scope': 'events:read events:subscribe'}, {}, PIN, ROUTE))
                self.assertIs(result[0], cfg['mcp_servers']['guildworks']['url'])
                self.assertIs(result[1], cfg['mcp_servers']['guildworks']['oauth'])

    def test_reject_noncanonical_authority(self):
        for base in ('http://app.guildworks.io', 'https://app.guildworks.io:443',
                     'https://app.guildworks.io:8443', 'https://app.guildworks.io.evil.invalid',
                     'https://app.guildworks.io.', 'https://APP.guildworks.io',
                     'https://staging.guildworks.io', 'https://app%2eguildworks.io',
                     'https://dummy@app.guildworks.io', 'https://dummy:dummy@app.guildworks.io',
                     'https://app.guildworks.io@host.invalid', '//app.guildworks.io',
                     ' https://app.guildworks.io', 'https://app.guildworks.io\\'):
            with self.subTest(base=base), self.assertRaises(Stop):
                self.read_options(self.config(base + '/mcp/hermes'))

    def test_reject_noncanonical_path(self):
        for path in ('/MCP/hermes', '/mcpx', '/mcp/', '/mcp/agents', '/mcp//hermes',
                     '/mcp/hermes/', '/mcp/hermes/extra', '/mcp/-hermes', '/mcp/hermes-',
                     '/mcp/HerMes', '/mcp/her_mes', '/mcp/hérmes', '/mcp/' + 'a' * 41,
                     '/mcp/./hermes', '/x/../mcp/hermes', '/mcp/%2E%2E/mcp/hermes',
                     '/mcp/%68ermes', '/mcp/%2Fhermes', '/mcp/hermes%2fextra',
                     '/mcp/hermes%5Cextra', '/mcp/hermes%252Fextra', '/mcp/hermes\\extra',
                     '/mcp/hermes?', '/mcp/hermes?x=1', '/mcp/hermes#', '/mcp/hermes#x',
                     '/mcp/hermes\n', '/mcp/hermes\t', '/mcp/hermes ', '/mcp/hermes\x00'):
            with self.subTest(path=path), self.assertRaises(Stop):
                self.read_options(self.config(ORIGIN + path))

    def test_explicit_id_must_be_canonical_and_exact_pin(self):
        for value, pin in (('oa_other', PIN), (PIN.lower(), PIN), ('abc', 'abc'), ('oa_', 'oa_'),
                           ('oa_' + 'x' * 65, 'oa_' + 'x' * 65), ('oa_%41bC-01_x', PIN),
                           (PIN + '/extra', PIN), (PIN + '?', PIN), (PIN + '#', PIN)):
            with self.subTest(value=value, pin=pin), self.assertRaises(Stop):
                self.read_options(self.config(f'{ORIGIN}/mcp/agents/{value}', pin=pin))
        self.read_options(self.config(f'{ORIGIN}/mcp/agents/oa_x', pin='oa_x'))
        longest = 'oa_' + 'X' * 64
        self.read_options(self.config(f'{ORIGIN}/mcp/agents/{longest}', pin=longest))

    def test_require_valid_pin_and_existing_oauth_connector_shape(self):
        for cfg in (self.config(ORIGIN + '/mcp/hermes', pin=None),
                    self.config(ORIGIN + '/mcp/hermes', auth='bearer'),
                    self.config(ORIGIN + '/mcp/hermes', enabled=False),
                    self.config(ORIGIN + '/mcp/hermes', headers={'Host': 'dummy'}),
                    self.config(ORIGIN + '/mcp/hermes', headers={'Authorization': 'dummy'}),
                    self.config(ORIGIN + '/mcp/hermes', headers=[]),
                    self.config(None)):
            with self.assertRaises(Stop):
                self.read_options(cfg)

    def test_fixture_exception_is_explicit_and_loopback_only(self):
        url = 'http://127.0.0.1:12345/mcp/hermes'
        headers = {'Host': 'gw-gateway-fixture.test'}
        self.assertEqual(self.read_options(self.config(url, headers=headers), fixture=True)[0], url)
        with self.assertRaises(Stop):
            self.read_options(self.config(url, headers=headers))
        for base in ('http://localhost:12345', 'http://127.0.0.2:12345', 'http://127.0.0.1:65536',
                     'http://127.0.0.1:0', 'http://127.0.0.1', 'http://user@127.0.0.1:12345'):
            with self.subTest(base=base), self.assertRaises(Stop):
                self.read_options(self.config(base + '/mcp/hermes', headers=headers), fixture=True)
        with self.assertRaises(Stop):
            self.read_options(self.config(url, headers={'Authorization': 'dummy'}), fixture=True)

    def test_sidecar_keeps_shared_connector_only(self):
        cfg = self.config(ORIGIN + '/mcp')
        self.assertEqual(connector(cfg, False)[0], ORIGIN + '/mcp')
        with self.assertRaises(Stop):
            connector(self.config(ORIGIN + '/mcp/hermes'), False)


if __name__ == '__main__':
    unittest.main()
