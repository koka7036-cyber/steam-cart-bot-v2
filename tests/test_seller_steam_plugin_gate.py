from types import SimpleNamespace
from unittest.mock import patch

import pytest

from services.seller_operations import SellerOperations


def test_disabled_steam_never_calls_planner(tmp_path):
    def require(identity):
        assert identity == "steam"
        raise ValueError("Модуль выключен")

    workspace = SimpleNamespace(root=tmp_path, isolated=True, require_plugin=require)
    operations = SellerOperations(workspace)
    with patch("services.playerok_steam_runtime.создать_планировщик_steam_playerok") as factory:
        planner = operations._steam_planner(object())
        with pytest.raises(ValueError, match="Модуль выключен"):
            planner(None, None, 1, [])
        factory.return_value.assert_not_called()
