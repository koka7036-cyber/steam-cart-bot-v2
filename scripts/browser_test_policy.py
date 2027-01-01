"""Явный выбор локального браузера для приёмочных тестов."""
import os


def bundled_chromium():
    return os.environ.get("SCB_TEST_BROWSER") == "chromium"


def chromium_options(options):
    """В opt-in режиме использовать Chromium из кеша Playwright."""
    result = dict(options)
    if bundled_chromium() and result.get("channel") == "msedge":
        result.pop("channel")
    return result
