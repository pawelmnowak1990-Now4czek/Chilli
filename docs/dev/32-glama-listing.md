# 32. Glama listing and README badge

What: Chilli is listed in the Glama MCP directory
(https://glama.ai/mcp/servers/pawelmnowak1990-Now4czek/chilli), and the README shows its score badge.
The badge (with a backlink to the listing) is what punkpeye/awesome-mcp-servers checks before merging an entry.

How Glama tests it: the build spec lives in Glama's admin panel, not in this repository. It installs
`requirements.txt` on Python 3.12 and starts only the MCP server over stdio, without Postgres:

    mcp-proxy -- python -c "from app.mcp_server import server; server.run()"

That is enough for Glama to list the 18 tools; calling a tool in that image fails, because there is no
database. Auto-Release is on, so each GitHub release is rebuilt by Glama.
