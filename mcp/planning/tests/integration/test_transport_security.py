"""Planning applies the shared Host/Origin contract at startup."""

from test_support.transport_security import TransportSecurityContract


class TestTransportSecurity(TransportSecurityContract):
    server_module = "planning_mcp.server"
