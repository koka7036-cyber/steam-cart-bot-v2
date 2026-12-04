import pytest

from product_identity import ProductIdentity, product_identity_from_config


def test_product_identity_resolves_only_explicit_mapping():
    config = {
        "products": {
            "steam-card-1": {
                "source": "steam",
                "source_product_id": "game-123",
                "name": "Example Steam Card Set",
                "inventory_key": "Example Game",
            }
        }
    }

    identity = product_identity_from_config(config, "Example Game")

    assert identity == ProductIdentity(
        product_id="steam-card-1",
        source="steam",
        source_product_id="game-123",
        name="Example Steam Card Set",
        inventory_key="Example Game",
    )


def test_product_identity_does_not_infer_missing_mapping():
    config = {"products": {}}

    assert product_identity_from_config(config, "Example Game") is None


def test_product_identity_rejects_duplicate_inventory_mapping():
    config = {
        "products": {
            "steam-card-1": {
                "source": "steam",
                "source_product_id": "game-123",
                "name": "First",
                "inventory_key": "Example Game",
            },
            "steam-card-2": {
                "source": "steam",
                "source_product_id": "game-456",
                "name": "Second",
                "inventory_key": "Example Game",
            },
        }
    }

    with pytest.raises(ValueError, match="multiple products"):
        product_identity_from_config(config, "Example Game")


def test_product_identity_rejects_partial_mapping():
    config = {
        "products": {
            "steam-card-1": {
                "source": "steam",
                "inventory_key": "Example Game",
            }
        }
    }

    with pytest.raises(ValueError, match="source_product_id"):
        product_identity_from_config(config, "Example Game")
