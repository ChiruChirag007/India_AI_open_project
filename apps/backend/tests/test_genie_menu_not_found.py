from app.agent.genie import ChatSession, make_tools
from app.commerce.domain import CommerceError


def test_unknown_restaurant_menu_returns_tool_error(monkeypatch):
    def missing_restaurant(_restaurant_id):
        raise CommerceError("Restaurant not found.")

    monkeypatch.setattr("app.agent.genie.get_restaurant_menu", missing_restaurant)
    get_menu = next(tool for tool in make_tools("user", ChatSession())
                    if tool.name == "get_menu")

    result = get_menu.invoke({"restaurant_id": "Spice House 7"})

    assert result == {"error": "Restaurant not found."}
