import asyncio
from app.mcp.server import build_server
def test_mcp_tool_schemas():
    server = build_server(lambda: "test-profile")
    tools = asyncio.run(server.list_tools())
    by_name = {tool.name: tool for tool in tools}
    assert len(by_name) == 8
    for tool in tools:
        assert tool.inputSchema is not None
        assert tool.outputSchema is not None
    place_schema = by_name["place_order"].inputSchema
    assert "confirmation_id" in place_schema["properties"]
    assert "confirmation_id" in place_schema["required"]