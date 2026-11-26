"""Safe pagination for the Steam Community inventory endpoint."""
from collections.abc import Callable
from typing import Any


class SteamInventoryPaginationError(RuntimeError):
    """Raised when Steam returns an incomplete or inconsistent inventory page."""


class SteamInventoryRateLimitError(RuntimeError):
    """Raised when Steam asks the client to slow down."""


def collect_inventory_pages(
    fetch_page: Callable[[str | None], dict[str, Any]],
    *,
    max_pages: int = 100,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Fetch and combine every inventory page, failing closed on partial results.

    fetch_page receives None for the first page and the previous page's
    last_assetid for each subsequent request. No partial result is returned
    when pagination fails, a cursor repeats, or the page limit is exceeded.
    """
    if not isinstance(max_pages, int) or isinstance(max_pages, bool) or max_pages < 1:
        raise ValueError("max_pages должен быть положительным целым числом")

    assets: list[dict[str, Any]] = []
    descriptions: dict[str, dict[str, Any]] = {}
    seen_assets: dict[str, dict[str, Any]] = {}
    seen_cursors: set[str] = set()
    cursor: str | None = None

    for _page_number in range(1, max_pages + 1):
        page = fetch_page(cursor)
        if not isinstance(page, dict) or not page.get("success"):
            raise SteamInventoryPaginationError(
                "Steam вернул неуспешную страницу инвентаря."
            )

        page_assets = page.get("assets", [])
        page_descriptions = page.get("descriptions", [])
        if not isinstance(page_assets, list) or not isinstance(page_descriptions, list):
            raise SteamInventoryPaginationError(
                "Steam вернул некорректный формат assets/descriptions."
            )

        for asset in page_assets:
            if (
                not isinstance(asset, dict)
                or asset.get("assetid") is None
                or asset.get("classid") is None
                or asset.get("instanceid") is None
            ):
                raise SteamInventoryPaginationError(
                    "В ответе Steam у предмета отсутствует assetid/classid/instanceid."
                )
            asset_id = str(asset["assetid"]).strip()
            if not asset_id.isdigit():
                raise SteamInventoryPaginationError(
                    "Steam вернул некорректный assetid; кэш не обновлён."
                )
            previous_asset = seen_assets.get(asset_id)
            if previous_asset is not None:
                # Some inventory implementations may repeat the boundary item.
                # Ignore an identical copy, but reject conflicting data.
                if previous_asset != asset:
                    raise SteamInventoryPaginationError(
                        "Steam вернул разные данные для одного assetid; кэш не обновлён."
                    )
                continue
            seen_assets[asset_id] = asset
            assets.append(asset)

        for description in page_descriptions:
            if not isinstance(description, dict):
                raise SteamInventoryPaginationError(
                    "Steam вернул некорректное описание предмета."
                )
            class_id = description.get("classid")
            instance_id = description.get("instanceid")
            if class_id is None or instance_id is None:
                raise SteamInventoryPaginationError(
                    "В описании предмета Steam отсутствуют classid/instanceid."
                )
            descriptions[f"{class_id}_{instance_id}"] = description

        has_more = page.get("more_items") in (1, True, "1")
        if not has_more:
            for asset in assets:
                description_key = f"{asset['classid']}_{asset['instanceid']}"
                if description_key not in descriptions:
                    raise SteamInventoryPaginationError(
                        "Для одного или нескольких предметов Steam не вернул описание; кэш не обновлён."
                    )
            return assets, descriptions

        next_cursor = str(page.get("last_assetid") or "").strip()
        if not next_cursor.isdigit():
            raise SteamInventoryPaginationError(
                "Steam сообщил о следующей странице, но не вернул last_assetid."
            )
        if next_cursor == cursor or next_cursor in seen_cursors:
            raise SteamInventoryPaginationError(
                "Steam повторил курсор пагинации; загрузка остановлена."
            )

        seen_cursors.add(next_cursor)
        cursor = next_cursor

    raise SteamInventoryPaginationError(
        f"Превышен лимит страниц инвентаря Steam ({max_pages}); кэш не обновлён."
    )


class SteamCardCatalogError(RuntimeError):
    """The badge page does not establish an unambiguous complete card catalog."""


def parse_badge_card_names(page: str) -> tuple[str, ...]:
    """Read English badge titles, excluding owned quantities and unrelated text.

    A title must belong to exactly one complete badge card slot. Never infer
    completeness from inventory counts or accept a login/error/partial page.
    """
    from html.parser import HTMLParser

    class Parser(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.stack = []
            self.slot = None
            self.names = []
            self.invalid = False
            self.catalog_depth = None
            self.catalog_complete = False

        def handle_starttag(self, tag, attrs):
            if tag != "div":
                return
            classes = set(dict(attrs).get("class", "").split())
            self.stack.append(classes)
            if "badge_card_set_cards" in classes:
                if self.catalog_depth is not None or self.catalog_complete:
                    self.invalid = True
                self.catalog_depth = len(self.stack)
            if "badge_card_set_card" in classes:
                if self.slot is not None or self.catalog_depth is None:
                    self.invalid = True
                self.slot = {"depth": len(self.stack), "titles": 0, "text": []}
            if self.slot is not None and "badge_card_set_title" in classes:
                self.slot["titles"] += 1

        def handle_data(self, data):
            if self.slot is None:
                return
            inside = self.stack[self.slot["depth"]:]
            if (any("badge_card_set_title" in c for c in inside)
                    and not any("badge_card_set_text_qty" in c for c in inside)):
                self.slot["text"].append(data)

        def handle_endtag(self, tag):
            if tag != "div":
                return
            if not self.stack:
                self.invalid = True
                return
            if self.slot is not None and len(self.stack) == self.slot["depth"]:
                name = " ".join("".join(self.slot["text"]).split())
                if self.slot["titles"] != 1 or not name:
                    self.invalid = True
                self.names.append(name)
                self.slot = None
            if self.catalog_depth == len(self.stack):
                self.catalog_complete = True
                self.catalog_depth = None
            self.stack.pop()

    if not isinstance(page, str) or not page:
        raise SteamCardCatalogError("Пустая страница каталога карточек.")
    parser = Parser()
    parser.feed(page)
    parser.close()
    if (parser.invalid or parser.slot is not None or not parser.catalog_complete
            or parser.catalog_depth is not None
            or not 5 <= len(parser.names) <= 15
            or len(set(parser.names)) != len(parser.names)):
        raise SteamCardCatalogError("Полный каталог карточек Steam не подтверждён.")
    return tuple(parser.names)


def complete_inventory_catalog(games, fetch_badge_page):
    """Add missing types without inventing assets; retain unverified stock separately."""
    import copy
    import re
    completed = copy.deepcopy(games)
    catalog = {}
    for game, cards in completed.items():
        app_ids = {name.split("-", 1)[0] for name in cards}
        if len(app_ids) != 1:
            continue
        app_id = next(iter(app_ids))
        if not re.fullmatch(r"[1-9][0-9]*", app_id):
            continue
        try:
            names = parse_badge_card_names(fetch_badge_page(app_id))
        except SteamCardCatalogError:
            continue
        expected = [app_id + "-" + name for name in names]
        if not set(cards).issubset(expected):
            continue
        for name in expected:
            cards.setdefault(name, [])
        catalog[game] = {"app_id": app_id, "card_names": expected}
    return completed, catalog


def game_catalog_verified(cache, game, cards):
    """Legacy caches and malformed/mismatched catalogs never establish full sets."""
    if not isinstance(cache, dict) or cache.get("card_catalog_version") != 1:
        return False
    catalogs = cache.get("card_catalog")
    entry = catalogs.get(game) if isinstance(catalogs, dict) else None
    if not isinstance(entry, dict):
        return False
    names = entry.get("card_names")
    app_id = entry.get("app_id")
    return bool(isinstance(app_id, str) and app_id.isascii() and app_id.isdigit()
                and int(app_id) > 0 and isinstance(names, list)
                and 5 <= len(names) <= 15
                and all(isinstance(n, str) and n.startswith(app_id + "-") for n in names)
                and len(set(names)) == len(names)
                and isinstance(cards, dict) and set(cards) == set(names))
