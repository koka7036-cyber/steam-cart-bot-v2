"""Экран управления встроенными интеграциями."""
PAGE = """
<section class="страница" data-page="seller-plugins" hidden>
  <h2 id="seller-plugins">Плагины и подключения</h2>
  <p>Встроенные интеграции магазина. Проверка связи выполняет только чтение по вашему запросу.</p>
  <p class="plugin-links"><a href="#подключение-магазина">Настроить подключения</a>
    <a href="#раздел-steam-asf-система">Steam / ASF</a>
    <a href="#раздел-модули">Подписанные пакеты расширений</a></p>
  <p>Для проверки поставщика сначала прочитайте каталог в разделе «Начало работы» и укажите валюту.</p>
  <button type="button" id="builtin-plugin-refresh">Обновить список</button>
  <p id="builtin-plugin-message" role="status" aria-live="polite"></p>
  <div id="builtin-plugin-list"></div>
  <h3>Журнал модуля</h3>
  <p id="builtin-plugin-log-title">Выберите журнал в строке модуля.</p>
  <ul id="builtin-plugin-logs"></ul>
  <p>Встроенные модули обновляются вместе с приложением. Внешний код здесь не загружается.</p>
</section>
<style>
[data-page="seller-plugins"] > h2, [data-page="студия-лотов"] > h2 {
  position:static; width:auto; height:auto; margin:18px 0 8px; overflow:visible;
  clip:auto; white-space:normal; scroll-margin-top:155px;
}
[data-page="seller-plugins"] .plugin-links{display:flex;flex-wrap:wrap;gap:8px 18px}
#builtin-plugin-list{border:1px solid var(--граница);border-radius:12px;overflow:hidden}
.builtin-plugin{display:grid;grid-template-columns:minmax(150px,1fr) minmax(130px,1fr) auto;
  align-items:center;gap:8px 16px;padding:12px 16px;background:var(--фон-карточки);
  border-bottom:1px solid var(--граница)}
.builtin-plugin:last-child{border-bottom:0}
.builtin-plugin h3,.builtin-plugin p{margin:0}
.builtin-plugin h3{font-size:1rem}
.builtin-plugin small{color:var(--текст-вторичный)}
.builtin-plugin .plugin-actions{display:flex;flex-wrap:wrap;gap:4px}
.builtin-plugin button{min-height:36px;margin:0;padding:6px 10px;font-size:.86rem;
  background:var(--фон-поля);color:var(--текст-основной);border-color:var(--граница)}
.builtin-plugin details{grid-column:1 / -1;color:var(--текст-вторичный);font-size:.9rem}
.builtin-plugin summary{cursor:pointer;width:fit-content}
.builtin-plugin details p{margin-top:5px}
@media(max-width:1050px){.builtin-plugin{grid-template-columns:minmax(130px,1fr) minmax(120px,1fr)}
  .builtin-plugin .plugin-actions{grid-column:1 / -1}}
@media(max-width:520px){.builtin-plugin{grid-template-columns:minmax(0,1fr)}}
</style>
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
      const item = document.createElement('article'); item.className = 'builtin-plugin';
      const identity = document.createElement('div');
      const title = document.createElement('h3'); title.textContent = row.name;
      const version = document.createElement('small'); version.textContent = 'Версия ' + row.version;
      identity.append(title, version);
      const state = document.createElement('p'); state.textContent = row.message;
      const actions = document.createElement('div'); actions.className = 'plugin-actions';
      const details = document.createElement('details');
      const summary = document.createElement('summary'); summary.textContent = 'Возможности и права';
      const detail = document.createElement('p');
      const labels = {'catalog.read':'Чтение каталога', 'orders.read':'Чтение заказов', 'inventory.read':'Чтение инвентаря'};
      detail.textContent = [row.capabilities.join(' · '), row.limitation,
        'Права · ' + (row.permissions.map(p => labels[p] || p).join(', ') || 'Нет')].filter(Boolean).join(' — ');
      details.append(summary, detail);
      if (row.supported) {
        const change = async enabled => {
          if (!window.confirm((enabled ? 'Включить' : 'Выключить') + ' модуль «' + row.name + '»?')) return;
          const result = await request('plugin_set_enabled', {id:row.id, enabled, confirm:true});
          render(result.plugins); message.textContent = 'Состояние сохранено.';
        };
        actions.append(button(row.enabled ? 'Выключить' : 'Включить', () => change(!row.enabled)));
        if (row.enabled && ['stopped','update_required'].includes(row.state))
          actions.append(button('Повторить запуск', () => change(true)));
        if (row.can_check && row.enabled) actions.append(button('Проверить чтение', async () => {
          message.textContent = 'Проверяем доступ…';
          const result = await request('plugin_health', {id:row.id});
          render(result.plugins);
          const checked = result.plugins.find(plugin => plugin.id === row.id);
          message.textContent = checked ? checked.name + ' · ' + checked.message :
            'Результат проверки не подтверждён. Обновите список модулей.';
        }));
        actions.append(button('Журнал', async () => {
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
      item.append(identity, state, actions, details); list.append(item);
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
