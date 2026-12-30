"""MCP client middleware end-to-end tests, under the name the integrations
matrix runs (``test_e2e_<framework>.py``). The tests live in
test_mcp_client.py; importing them here makes the mcp-client matrix job
run them and fail if they skip.
"""

from test_mcp_client import *  # noqa: F401,F403
