import ast
import html
import json
import logging
from pathlib import Path
import re
from unittest.mock import Mock

import pytest
import requests


@pytest.mark.parametrize("http_error", (False, True))
def test_chat_message_requires_successful_page_before_posting(http_error):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "send_funpay_chat_message"
    )
    page = Mock()
    page.text = '<div data-app-data="{&quot;userId&quot;: 123, &quot;csrf-token&quot;: &quot;test-csrf&quot;}"></div>'
    if http_error:
        page.raise_for_status.side_effect = requests.HTTPError("test HTTP 503")
    session = Mock()
    session.get.return_value = page
    session.post.return_value.json.return_value = {"response": {"error": 0}}
    config = {"golden_key": "test-key", "seen_msgs": {}}
    save = Mock()
    namespace = {
        "get_fp_session": lambda: (session, config, None),
        "re": re, "json": json, "html": html, "logging": logging,
        "save_json": save, "FP_CONFIG_FILE": "config.json",
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    ok, detail = namespace["send_funpay_chat_message"]("node-1", "Support message")

    assert ok is not http_error
    if http_error:
        assert "test HTTP 503" in detail
        session.post.assert_not_called()
        save.assert_not_called()
        assert config == {"golden_key": "test-key", "seen_msgs": {}}
    else:
        session.post.assert_called_once()
        save.assert_called_once_with("config.json", config)
