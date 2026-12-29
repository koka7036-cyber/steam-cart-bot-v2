"""Экран первого запуска рабочего профиля."""

NAV = '<a href="#подключение-магазина" aria-label="Начало работы"><span class="название-ссылки">Начало работы</span></a>'

PAGE = """
<section class="страница" data-page="подключение-магазина" hidden>
  <h2 id="подключение-магазина">Начало работы</h2>
  <div class="card">
    <h3>Рабочий профиль магазина</h3>
    <p>Каталог и настройки сохраняются на этом компьютере. Подключения проверяются только по вашему запросу. Автовыдача выключена.</p>
    <form id="workspace-settings">
      <label>Название магазина <input id="workspace-name" required maxlength="80"></label>
      <label>Валюта <select id="workspace-currency"><option value="RUB">RUB · рубль</option><option value="USD">USD · доллар</option><option value="EUR">EUR · евро</option><option value="KZT">KZT · тенге</option><option value="UAH">UAH · гривна</option></select></label>
      <label>Telegram ID администратора <input id="workspace-admin" inputmode="numeric" placeholder="Необязательно"></label>
      <button type="submit">Сохранить настройки</button>
    </form>
    <p id="workspace-profile" role="status"></p>
  </div>
  <div class="card"><h3>Подключения</h3>
    <p>Ключи сохраняются в диспетчере учётных данных Windows. Существующие записи не заменяются. Проверка выполняет только чтение.</p>
    <div id="workspace-services"></div>
  </div>
  <div class="card"><h3>Чтение площадок</h3>
    <p>Запрос выполняется по нажатию. Данные не изменяются и не сохраняются в профиле. Доступны последние 10 сделок и первые 24 чата Playerok.</p>
    <form id="workspace-funpay-listing">
      <label>Номер лота FunPay <input id="workspace-funpay-id" inputmode="numeric" pattern="[1-9][0-9]{0,14}" required></label>
      <button type="submit" disabled>Прочитать лот</button>
    </form>
    <button id="workspace-playerok-orders" type="button" disabled>Прочитать сделки Playerok</button>
    <button id="workspace-playerok-chats" type="button" disabled>Прочитать чаты Playerok</button>
    <form id="workspace-chat-form" hidden>
      <label>Чат <select id="workspace-chat-select"></select></label>
      <button type="submit">Прочитать сообщения</button>
    </form>
    <p id="workspace-market-status" role="status"></p>
    <ul id="workspace-market-results" aria-live="polite"></ul>
  </div>
  <div class="card"><h3>Помощник Telegram</h3>
    <p>Команды чтения доступны только указанному администратору в личном чате. Помощник запускается вручную и остановится вместе с приложением.</p>
    <p id="workspace-telegram-state" role="status"></p>
    <button id="workspace-telegram-start" type="button">Запустить помощника</button>
    <button id="workspace-telegram-stop" type="button">Остановить помощника</button>
  </div>
  <div class="card"><h3>Проверка заказа без торговых операций</h3>
    <p>Отдельная база в памяти проверяет оплату, резерв, имитацию выдачи, повторы и восстановление. Рабочий склад не меняется.</p>
    <button id="workspace-scenario" type="button">Запустить проверку заказа</button>
    <button id="workspace-sandbox" type="button">Открыть отдельный тестовый профиль</button>
    <ul id="workspace-steps" aria-live="polite"></ul>
  </div>
</section>
"""

SCRIPT = r"""
(() => {
  const token = () => document.querySelector('#токен').value.trim();
  const services = document.querySelector('#workspace-services');
  const profile = document.querySelector('#workspace-profile');
  const name = document.querySelector('#workspace-name');
  const currency = document.querySelector('#workspace-currency');
  const admin = document.querySelector('#workspace-admin');
  const productForm = document.querySelector('#товар-создание');
  const productId = productForm.querySelector('[data-product="product_id"]');
  const productCurrency = productForm.querySelector('[data-product="currency"]');
  let workspaceCurrency = 'RUB';
  function prepareProduct() {
    if (!productId.value) {
      productId.value = 'product-' + crypto.randomUUID();
      productId.closest('label').style.display = 'none';
    }
    if (!productCurrency.value) productCurrency.value = workspaceCurrency;
  }
  productForm.addEventListener('reset', () => setTimeout(prepareProduct, 0));
  const startTelegram = document.querySelector('#workspace-telegram-start');
  const stopTelegram = document.querySelector('#workspace-telegram-stop');
  const telegramState = document.querySelector('#workspace-telegram-state');
  const help = {
    telegram: 'Создайте бота в BotFather и внесите выданный токен. Проверка использует getMe и не отправляет сообщения.',
    funpay: 'Укажите разрешённый ключ своей сессии FunPay. Проверка открывает страницу профиля без изменения лотов.',
    playerok: 'Получите официальный ключ в настройках Playerok. Проверка читает профиль продавца.',
    steam: 'Выберите настроенный экземпляр в разделе Steam и ASF. Программа не запускает ASF автоматически.',
    stock: 'Создайте товар в каталоге, затем настройте защищённый цифровой склад перед импортом материалов.',
    suppliers: 'Откройте раздел поставщиков для настройки источников и просмотра сохранённых каталогов.'
  };
  const sections = {steam:'раздел-steam', stock:'раздел-склад', suppliers:'раздел-поставщики'};
  async function request(body) {
    const response = await fetch('/api/workspace', {method:body ? 'POST' : 'GET', cache:'no-store',
      headers:{Authorization:'Bearer ' + token(), ...(body ? {'Content-Type':'application/json'} : {})},
      ...(body ? {body:JSON.stringify(body)} : {})});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Операция не выполнена.');
    return result;
  }
  function node(tag, text) { const el = document.createElement(tag); if (text) el.textContent = text; return el; }
  function render(data) {
    workspaceCurrency = data.settings.currency;
    prepareProduct();
    if (data.isolated) {
      document.querySelector('#режим-режима').textContent = 'Тестовый профиль';
      document.querySelector('.режим-просмотра').textContent = 'Изолированный тестовый профиль. Используйте только синтетические данные. Внешняя сеть отключена.';
    }
    name.value = data.settings.name;
    if (![...currency.options].some(o => o.value === data.settings.currency)) currency.add(new Option(data.settings.currency, data.settings.currency));
    currency.value = data.settings.currency;
    admin.value = data.settings.admin_id || '';
    telegramState.textContent = data.telegram_state;
    document.querySelector('#workspace-sandbox').hidden = data.isolated;
    startTelegram.disabled = data.isolated || data.telegram_running || !data.settings.admin_id;
    stopTelegram.disabled = !data.telegram_running;
    document.querySelector('#workspace-funpay-listing button').disabled =
      data.isolated || !data.services.find(s => s.id === 'funpay').configured;
    for (const id of ['workspace-playerok-orders', 'workspace-playerok-chats']) {
      document.getElementById(id).disabled = data.isolated || !data.services.find(s => s.id === 'playerok').configured;
    }
    profile.textContent = (data.isolated ? 'Тестовый профиль · ' : 'Рабочий профиль · ') + data.profile;
    services.replaceChildren();
    for (const service of data.services) {
      const box = node('div'); box.className = 'card';
      box.append(node('h4', service.title), node('p', service.state), node('p', help[service.id]));
      const message = node('p'); message.setAttribute('role','status');
      if (['telegram','funpay','playerok'].includes(service.id)) {
        if (!service.configured && !data.isolated) {
          const form = node('form'); const label = node('label', 'Ключ подключения ');
          const input = node('input'); input.type = 'password'; input.autocomplete = 'off'; input.required = true;
          input.maxLength = 2048; label.append(input);
          const save = node('button', 'Сохранить в Windows'); save.type = 'submit'; form.append(label, save);
          form.addEventListener('submit', async e => { e.preventDefault(); const value = input.value; input.value = ''; save.disabled = true;
            try { await request({action:'secret', service:service.id, value}); render(await request()); }
            catch (err) { message.textContent = err.message; } finally { save.disabled = false; }
          }); box.append(form);
        }
        const check = node('button', 'Проверить доступ'); check.type = 'button'; check.disabled = !service.configured;
        check.addEventListener('click', async () => { check.disabled = true; message.textContent = 'Проверяю чтение…';
          try { render(await request({action:'check', service:service.id})); }
          catch (err) { message.textContent = err.message; } finally { check.disabled = false; }
        }); box.append(check);
      } else {
        if (service.id === 'stock' && !data.vault_configured && !data.isolated) {
          const provision = node('button', 'Подготовить защищённый склад'); provision.type = 'button';
          provision.addEventListener('click', async () => {
            if (!window.confirm('Создать новый ключ шифрования склада в диспетчере Windows? Сохраните доступ к этому профилю Windows для восстановления.')) return;
            provision.disabled = true;
            try { render(await request({action:'provision_vault', confirm:true})); }
            catch (err) { message.textContent = err.message; } finally { provision.disabled = false; }
          }); box.append(provision);
        }
        const link = node('a', 'Открыть раздел'); link.href = '#' + sections[service.id];
        link.dataset.dashboardPage = service.id === 'steam' ? 'раздел-steam' : sections[service.id];
        link.addEventListener('click', e => { e.preventDefault(); activateDashboardPage(link.dataset.dashboardPage, true); });
        box.append(link);
      }
      box.append(message); services.append(box);
    }
  }
  const marketStatus = document.querySelector('#workspace-market-status');
  const marketResults = document.querySelector('#workspace-market-results');
  const chatForm = document.querySelector('#workspace-chat-form');
  const chatSelect = document.querySelector('#workspace-chat-select');
  async function marketRead(operation, identity) {
    marketStatus.textContent = 'Читаю данные площадки…';
    marketResults.replaceChildren(); chatForm.hidden = true;
    try {
      const data = await request({action:'market_read', operation, ...(identity ? {identity} : {})});
      let lines = [];
      if (operation === 'funpay_listing') {
        lines = [data.name + ' · ' + (data.price ?? 'Цена неизвестна') + ' ' + (data.currency || '') +
          ' · Остаток: ' + (data.quantity ?? 'не подтверждён')];
      } else if (operation === 'playerok_orders') {
        lines = data.rows.map(r => r.name + ' · ' + r.status + ' · Количество: ' +
          (r.quantity ? r.quantity['значение'] + ' ' + r.quantity['единица'] : 'не подтверждено') + ' · ' + r.id);
        if (data.has_more) lines.push('Показана первая страница сделок.');
      } else if (operation === 'playerok_chats') {
        chatSelect.replaceChildren();
        for (const chat of data['чаты']) chatSelect.add(new Option(chat['заголовок'], chat['чат_id']));
        chatForm.hidden = !chatSelect.options.length;
        lines = data['чаты'].map(c => c['заголовок'] + ' · ' + c['предпросмотр']);
      } else {
        lines = data['сообщения'].map(m => m['отправитель'] + ' · ' + m['текст']);
        chatForm.hidden = false;
      }
      for (const line of lines) marketResults.append(node('li', line));
      marketStatus.textContent = lines.length ? 'Чтение завершено.' : 'Площадка вернула пустой список.';
    } catch (err) { marketStatus.textContent = err.message; }
  }
  document.querySelector('#workspace-funpay-listing').addEventListener('submit', e => {
    e.preventDefault(); void marketRead('funpay_listing', document.querySelector('#workspace-funpay-id').value.trim());
  });
  document.querySelector('#workspace-playerok-orders').addEventListener('click', () => void marketRead('playerok_orders'));
  document.querySelector('#workspace-playerok-chats').addEventListener('click', () => void marketRead('playerok_chats'));
  chatForm.addEventListener('submit', e => { e.preventDefault(); if (chatSelect.value) void marketRead('playerok_messages', chatSelect.value); });
  document.querySelector('#workspace-settings').addEventListener('submit', async e => { e.preventDefault();
    try { const id = admin.value.trim();
      if (id && (!/^[0-9]+$/.test(id) || !Number.isSafeInteger(Number(id)))) throw new Error('Проверьте Telegram ID администратора.');
      await request({action:'settings', name:name.value, currency:currency.value, admin_id:id ? Number(id) : null});
      if (productCurrency.value === workspaceCurrency) productCurrency.value = currency.value;
      workspaceCurrency = currency.value;
      profile.textContent = 'Настройки сохранены.'; }
    catch (err) { profile.textContent = err.message; }
  });
  startTelegram.addEventListener('click', async () => {
    if (!window.confirm('Запустить Telegram-помощника? Он будет отвечать на команды только указанного администратора. Не запускайте его одновременно с другим ботом на этом токене.')) return;
    try { render(await request({action:'start_telegram', confirm:true})); }
    catch (err) { telegramState.textContent = err.message; }
  });
  stopTelegram.addEventListener('click', async () => {
    try { render(await request({action:'stop_telegram'})); }
    catch (err) { telegramState.textContent = err.message; }
  });
  document.querySelector('#workspace-scenario').addEventListener('click', async e => {
    const button = e.currentTarget, list = document.querySelector('#workspace-steps'); button.disabled = true; list.replaceChildren();
    try { const result = await request({action:'scenario'}); for (const step of result.steps) list.append(node('li', step)); }
    catch (err) { list.append(node('li', err.message)); } finally { button.disabled = false; }
  });
  document.querySelector('#workspace-sandbox').addEventListener('click', async () => {
    try { await request({action:'open_sandbox'}); }
    catch (err) { profile.textContent = err.message; }
  });
  let attempts = 0;
  async function start() {
    if (!token()) { if (++attempts < 100) setTimeout(start, 200); return; }
    try { const data = await request(); render(data);
      if (!data.settings.configured && !location.hash) document.querySelector('nav a[href="#подключение-магазина"]').click();
    } catch (err) { profile.textContent = err.message; }
  }
  void start();
})();
"""
