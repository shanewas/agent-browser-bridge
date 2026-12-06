# For Glama's automated build/introspection: installs the published package and
# starts the MCP stdio server. Verified equivalent in a clean venv (2026-12-06):
# `agent-bridge mcp` answers initialize + tools/list (55 tools) with no browser
# or extension present, so Glama's sandbox introspection should pass.
FROM python:3.12-slim
RUN pip install --no-cache-dir agent-browser-bridge==4.5.0
CMD ["agent-bridge", "mcp"]
