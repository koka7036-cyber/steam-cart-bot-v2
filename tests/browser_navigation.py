"""Переходы по настоящему меню панели в браузерных тестах."""


def navigation_link(page, name, *, exact=True):
    """Раскрыть нужную группу через UI и вернуть ссылку для нажатия."""
    nav = page.locator('nav[aria-label="Основная навигация"]')
    nav.wait_for(state="visible")
    link = nav.get_by_role("link", name=name, exact=exact, include_hidden=True)
    count = link.count()
    if count == 0:
        return page.get_by_role("link", name=name, exact=exact)
    if count != 1:
        raise AssertionError(f"Неоднозначная ссылка меню {name}: {count}")
    group = link.locator("xpath=ancestor::section[@data-nav-group]")
    if not link.is_visible():
        toggle = group.locator(".группа-переключатель")
        mobile = page.evaluate("window.matchMedia('(max-width: 760px)').matches")
        if mobile:
            group_id = group.get_attribute("data-nav-group")
            page.get_by_label("Группа разделов").select_option(group_id)
        else:
            toggle.click()
    return link
