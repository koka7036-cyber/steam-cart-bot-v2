"""Экран управления встроенными интеграциями."""
PAGE = """
<section class="страница" data-page="seller-plugins" hidden>
  <h2 id="seller-plugins">Плагины и подключения</h2>
  <p>Управляйте встроенными модулями. Проверка связи выполняет только чтение по вашему запросу. Для проверки поставщика сначала прочитайте его каталог в разделе «Начало работы» и укажите валюту.</p>
  <p><a href="#подключение-магазина">Настроить подключения</a> · <a href="#раздел-steam-asf-система">Открыть Steam / ASF</a> · <a href="#раздел-модули">Подписанные пакеты расширений</a></p>
  <p id="builtin-plugin-message" role="status" aria-live="polite"></p>
  <button type="button" id="builtin-plugin-refresh">Обновить список</button>
  <div id="builtin-plugin-list"></div>
  <h3>Журнал модуля</h3>
  <p id="builtin-plugin-log-title">Выберите журнал в строке модуля.</p>
  <ul id="builtin-plugin-logs"></ul>
  <p>Встроенные модули обновляются вместе с приложением. Внешний код здесь не загружается.</p>
</section>
"""

SCRIPT = r"""
(() => {
  const list = document.querySelector('#builtin-plugin-list');
  if (!list) return;
  const message = document.querySelector('#builtin-plugin-message');
  const logTitle = document.querySelector('#builtin-plugin-log-title');
  const logs = document.querySelector('#builtin-plugin-logs');
  const events = {started:'Запущен', disabled:'Выключен', healthy:'Связь подтверждена',
    unhealthy:'Связь не подтверждена', health_failed:'Проверка не завершена',
    start_failed:'Ошибка запуска', stop_failed:'Ошибка остановки', configured:'Настройки изменены'};
  async function request(action, data = {}) {
    const response = await fetch('/api/workspace', {method:'POST', cache:'no-store',
      headers:{Authorization:'Bearer ' + document.querySelector('#токен').value.trim(),
        'Content-Type':'application/json'}, body:JSON.stringify({action, ...data})});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Операция не выполнена.');
    return result;
  }
  function button(text, fn) {
    const el = document.createElement('button');
    el.type = 'button'; el.textContent = text;
    el.addEventListener('click', async () => {
      el.disabled = true;
      try { await fn(); } catch (error) { message.textContent = error.message; }
      finally { el.disabled = false; }
    });
    return el;
  }
  function render(rows) {
    list.replaceChildren();
    for (const row of rows) {
      const card = document.createElement('div'); card.className = 'card';
      const title = document.createElement('h3'); title.textContent = row.name + ' · ' + row.version;
      const state = document.createElement('p'); state.textContent = row.message;
      const detail = document.createElement('p');
      detail.textContent = [row.capabilities.join(' · '), row.limitation].filter(Boolean).join(' — ');
      const rights = document.createElement('p');
      const labels = {'catalog.read':'Чтение каталога', 'orders.read':'Чтение заказов', 'inventory.read':'Чтение инвентаря'};
      rights.textContent = 'Права · ' + (row.permissions.map(p => labels[p] || p).join(', ') || 'Нет');
      card.append(title, state, detail, rights);
      if (row.supported) {
        card.append(button(row.enabled ? 'Выключить' : 'Включить', async () => {
          if (!window.confirm((row.enabled ? 'Выключить' : 'Включить') + ' модуль «' + row.name + '»?')) return;
          const result = await request('plugin_set_enabled', {id:row.id, enabled:!row.enabled, confirm:true});
          render(result.plugins); message.textContent = 'Состояние сохранено.';
        }));
        if (row.can_check && row.enabled) card.append(button('Проверить чтение', async () => {
          message.textContent = 'Проверяем доступ…';
          const result = await request('plugin_health', {id:row.id});
          render(result.plugins); message.textContent = 'Проверка завершена. См. состояние модуля.';
        }));
        card.append(button('Журнал', async () => {
          const result = await request('plugin_logs', {id:row.id});
          logTitle.textContent = row.name;
          logs.replaceChildren();
          for (const entry of result.entries) {
            const item = document.createElement('li');
            item.textContent = new Date(entry.created * 1000).toLocaleString('ru-RU') + ' · ' + (events[entry.event] || 'Событие модуля');
            logs.append(item);
          }
          if (!result.entries.length) logTitle.textContent += ' · Событий пока нет';
        }));
      }
      list.append(card);
    }
  }
  async function refresh() {
    const result = await request('plugin_list'); render(result.plugins); message.textContent = '';
  }
  document.querySelector('#builtin-plugin-refresh').addEventListener('click', () =>
    refresh().catch(error => { message.textContent = error.message; }));
  let attempts = 0;
  function start() {
    if (!document.querySelector('#токен')?.value.trim()) {
      if (++attempts < 100) setTimeout(start, 200);
      return;
    }
    refresh().catch(error => { message.textContent = error.message; });
  }
  start();
})();
"""
