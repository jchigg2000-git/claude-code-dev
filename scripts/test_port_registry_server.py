"""Regression tests for mcp-servers/port-registry/server.py: claim_port picks the right band,
skips taken and reserved ports, appends under one '## Claimed via MCP' header, and the MCP
handler answers its methods.

    python3 -m unittest scripts/test_port_registry_server.py

REGISTRY and LOCK point at a tempdir and _os_bound is patched, so no real port is bound and
~/Projects/portRegistry.md is never read or written.
"""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location(
    "port_registry_server",
    Path(__file__).resolve().parent.parent / "mcp-servers" / "port-registry" / "server.py")
srv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(srv)


class PortRegistry(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.registry = Path(self._tmp.name) / "portRegistry.md"
        self.registry.write_text("# Ports\n\nLast updated: 2020-01-01\n")
        for name, value in (("REGISTRY", str(self.registry)),
                            ("LOCK", str(self.registry) + ".lock")):
            p = mock.patch.object(srv, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.bound = set()
        p = mock.patch.object(srv, "_os_bound", lambda port: port in self.bound)
        p.start()
        self.addCleanup(p.stop)

    def test_bands(self):
        fe = srv.claim_port("app", "frontend")["port"]
        be = srv.claim_port("api", "backend")["port"]
        other = srv.claim_port("svc")["port"]
        self.assertTrue(5189 <= fe <= 5999, fe)
        self.assertTrue(8114 <= be <= 8999, be)
        self.assertTrue(8114 <= other <= 8999, other)

    def test_registry_port_skipped(self):
        self.registry.write_text("| 8114 | old-api | manual |\n")
        self.assertEqual(srv.claim_port("api")["port"], 8115)

    def test_single_header_and_date(self):
        srv.claim_port("one")
        srv.claim_port("two")
        text = self.registry.read_text()
        self.assertEqual(text.count("## Claimed via MCP"), 1)
        self.assertIn("| 8114 | one (backend)", text)
        self.assertIn("| 8115 | two (backend)", text)
        self.assertNotIn("Last updated: 2020-01-01", text)

    def test_reserved_8085_skipped(self):
        self.registry.write_text("| 8084 | x |\n")
        with mock.patch.dict(srv.BACKEND, {"start": 8084}):
            self.assertEqual(srv.claim_port("api")["port"], 8086)

    def test_os_bound_port_skipped(self):
        self.bound.add(8114)
        self.assertEqual(srv.claim_port("api")["port"], 8115)

    def test_handler(self):
        init = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(init["result"]["serverInfo"]["name"], "port-registry")

        tools = srv.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual([t["name"] for t in tools["result"]["tools"]],
                         ["claim_port", "get_registry"])

        reg = srv.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                          "params": {"name": "get_registry"}})
        self.assertEqual(reg["result"]["content"][0]["text"], self.registry.read_text())

        claim = srv.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                            "params": {"name": "claim_port",
                                       "arguments": {"project": "p", "kind": "ui"}}})
        self.assertEqual(json.loads(claim["result"]["content"][0]["text"])["port"], 5189)

        bad = srv.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                          "params": {"name": "nope"}})
        self.assertEqual(bad["error"]["code"], -32601)


if __name__ == "__main__":
    unittest.main()
