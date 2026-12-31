"""Экран первого запуска рабочего профиля."""

NAV = '<a href="#подключение-магазина" aria-label="Начало работы"><span class="название-ссылки">Начало работы</span></a>'

PAGE = """
<section class="страница" data-page="подключение-магазина" hidden>
  <h2 id="подключение-магазина">Начало работы</h2>
  <p>Подключите сервисы, проверьте доступ и отдельно настройте локальную обработку заказов.</p>
  <div class="workspace-tabs" role="group" aria-label="Разделы настройки">
    <button type="button" data-workspace-tab="connections" aria-pressed="true">Подключения</button>
    <button type="button" data-workspace-tab="suppliers" aria-pressed="false">Поставщики</button>
    <button type="button" data-workspace-tab="operations" aria-pressed="false">Заказы и сверка</button>
    <button type="button" data-workspace-tab="market" aria-pressed="false">Чтение площадок</button>
    <button type="button" data-workspace-tab="settings" aria-pressed="false">Профиль и Telegram</button>
    <button type="button" data-workspace-tab="sandbox" aria-pressed="false">Проверка</button>
  </div>
  <div data-workspace-panel="operations" hidden>
  <div class="card"><h3>Рабочая сверка заказов</h3>
    <p>Чтение сохраняет наблюдения и очередь. Локальный резерв разрешается отдельно. Выдача, сообщения и изменение лотов отключены. После перезапуска сверка остановлена.</p>
    <p id="operations-state" role="status">Загрузка состояния…</p>
    <label><input id="operations-process-local" type="checkbox"> Разрешить локальную обработку и резервирование. Проверка может читать ASF IPC и инвентари Steam</label>
    <button id="operations-start" type="button">Запустить чтение</button>
    <button id="operations-stop" type="button">Остановить сверку</button>
    <button id="operations-refresh" type="button">Обновить состояние</button>
    <ul id="operations-queues"></ul>
    <div id="operations-funpay-gaps"></div>
    <div id="operations-playerok-holds"></div>
    <div id="operations-orders"></div>
    <div id="operations-reviews"></div>
    <p id="operations-links"></p>
    <div id="operations-sandbox" hidden>
      <p>Проверка сохранённой очереди использует только синтетический заказ этого профиля. Поставьте его в очередь, перезапустите программу и обработайте.</p>
      <button id="operations-seed" type="button">Поставить тестовый заказ</button>
      <button id="operations-process" type="button">Обработать тестовую очередь</button>
      <button id="operations-deliver" type="button">Смоделировать выдачу и учёт</button>
      <p id="operations-test-result" role="status"></p>
    </div>
  </div>
  </div>
  <div data-workspace-panel="suppliers" hidden>
  <div class="card"><h3>Каталоги поставщиков</h3>
    <p>Проверка читает каталог. Поиск, сортировка и выбор товара доступны в <a href="#студия-лотов">студии лотов</a>. Закупки и изменение остатков отключены.</p>
    <label>Поставщик <select id="supplier-source"><option value="gengine">G-Engine</option><option value="littlefox">LittleFox</option></select></label>
    <p id="supplier-configured" role="status"></p>
    <form id="supplier-key-form">
      <label>Ключ подключения <input id="supplier-key" type="password" autocomplete="off" maxlength="2048" required></label>
      <button type="submit">Сохранить новый ключ в Windows</button>
    </form>
    <label>Валюта цены <select id="supplier-currency"><option>RUB</option><option>USD</option></select></label>
    <label><input id="supplier-confirm" type="checkbox"> Доступ к API разрешён поставщиком</label>
    <button id="supplier-check" type="button">Прочитать каталог</button>
    <p id="supplier-result" role="status"></p><ul id="supplier-offers"></ul>
    <h4>Автообновление каталога</h4>
    <p>Чтение каждые 10 минут только до закрытия приложения. Закупки и изменение остатков отключены.</p>
    <p id="supplier-refresh-state" role="status">Остановлено</p>
    <label><input id="supplier-refresh-confirm" type="checkbox"> Разрешаю регулярное чтение этого поставщика в текущем сеансе</label>
    <button id="supplier-refresh-start" type="button" disabled>Запустить автообновление</button>
    <button id="supplier-refresh-stop" type="button" disabled>Остановить автообновление</button>
  </div>
  </div>
  <div data-workspace-panel="settings" hidden>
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
  </div>
  <div data-workspace-panel="connections">
  <div class="card"><h3>Подключения</h3>
    <p>Ключи сохраняются в диспетчере учётных данных Windows. Существующие записи не заменяются. Проверка выполняет только чтение.</p>
    <p><a href="https://funpay.com/api/openapi" target="_blank" rel="noopener noreferrer">Официальная спецификация FunPay</a> ·
      <a href="https://playerok.com/api-keys" target="_blank" rel="noopener noreferrer">Ключи Playerok</a></p>
    <div id="workspace-services"></div>
  </div>
  <div class="card" id="seller-accounts"><h3>Дополнительные аккаунты продавцов</h3>
    <p>Отдельные подключения доступны для проверки чтения. Они не участвуют в автоматической сверке и выдаче.</p>
    <form id="seller-account-form">
      <label>Площадка <select id="seller-account-platform"><option value="FunPayOfficial">FunPay · официальный API</option><option value="FunPay">FunPay · прежнее подключение</option><option>Playerok</option></select></label>
      <label>Название аккаунта <input id="seller-account-label" maxlength="80" required></label>
      <label>Ключ <input id="seller-account-key" type="password" autocomplete="off" maxlength="2048" required></label>
      <button type="submit">Добавить ключ в Windows</button>
    </form>
    <p id="seller-account-message" role="status"></p><div id="seller-account-list"></div>
  </div>
  </div>
  <div data-workspace-panel="market" hidden>
  <div class="card"><h3>Чтение площадок</h3>
    <p>Запрос выполняется по нажатию. Данные не изменяются и не сохраняются в профиле. Доступны последние 10 сделок и первые 24 чата Playerok.</p>
    <p>FunPay API показывает игровой каталог и заказ по UID. Каталог площадки не является списком ваших лотов.</p>
    <button id="workspace-funpay-official-catalog" type="button" disabled>Прочитать каталог FunPay API</button>
    <div id="workspace-funpay-catalog" hidden>
      <label>Поиск по игре или разделу <input id="workspace-funpay-search" type="search" placeholder="Название или ID"></label>
      <ul id="workspace-funpay-games"></ul>
      <button id="workspace-funpay-prev" type="button">Назад</button>
      <span id="workspace-funpay-page"></span>
      <button id="workspace-funpay-next" type="button">Далее</button>
    </div>
    <form id="workspace-funpay-official-order">
      <label>UID заказа FunPay <input id="workspace-funpay-order-id" pattern="[A-Za-z0-9]{1,64}" required></label>
      <button type="submit" disabled>Прочитать заказ через API</button>
    </form>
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
  </div>
  <div data-workspace-panel="settings" hidden>
  <div class="card"><h3>Помощник Telegram</h3>
    <p>Команды чтения доступны только указанному администратору в личном чате. Помощник запускается вручную и остановится вместе с приложением.</p>
    <p id="workspace-telegram-state" role="status"></p>
    <button id="workspace-telegram-start" type="button">Запустить помощника</button>
    <button id="workspace-telegram-stop" type="button">Остановить помощника</button>
  </div>
  </div>
  <div data-workspace-panel="sandbox" hidden>
  <div class="card"><h3>Проверка заказа без торговых операций</h3>
    <p>Отдельная база в памяти проверяет оплату, резерв, имитацию выдачи, повторы и восстановление. Рабочий склад не меняется.</p>
    <button id="workspace-scenario" type="button">Запустить проверку заказа</button>
    <button id="workspace-sandbox" type="button">Открыть отдельный тестовый профиль</button>
    <ul id="workspace-steps" aria-live="polite"></ul>
  </div>
  </div>
</section>
<style>
.workspace-tabs{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}
.workspace-tabs button[aria-pressed="true"]{font-weight:700;outline:2px solid currentColor;outline-offset:1px}
[data-workspace-panel][hidden]{display:none!important}
</style>
"""

SCRIPT = r"""
(() => {
  const tabs = [...document.querySelectorAll('[data-workspace-tab]')];
  for (const tab of tabs) tab.addEventListener('click', () => {
    for (const button of tabs) button.setAttribute('aria-pressed', String(button === tab));
    for (const panel of document.querySelectorAll('[data-workspace-panel]'))
      panel.hidden = panel.dataset.workspacePanel !== tab.dataset.workspaceTab;
  });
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
    funpay_official: 'Официальная спецификация FunPay 0.4 использует cookie golden_key вашей сессии. Введите её только здесь, в локальном приложении. Запись хранится отдельно в Windows. Документация доступна по ссылке ниже.',
    funpay: 'Прежнее подключение. Оно не переносится в официальный API автоматически.',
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
  const accountForm = document.querySelector('#seller-account-form');
  const accountMessage = document.querySelector('#seller-account-message');
  const accountList = document.querySelector('#seller-account-list');
  const accountKey = document.querySelector('#seller-account-key');
  const accountLabels = new Map([['primary', 'Основной аккаунт']]);
  function showAccounts(rows) {
    for (const row of rows) accountLabels.set(row.id, row.label);
    accountList.replaceChildren();
    if (!rows.length) accountList.append(node('p','Дополнительных аккаунтов пока нет.'));
    const labels = {paid:'Оплачен',closed:'Закрыт',refunded:'Возврат',PAID:'Оплачен',PENDING:'Ожидает',
      SENT:'Отправлен',CONFIRMED:'Подтверждён',CONFIRMED_AUTOMATICALLY:'Подтверждён автоматически',ROLLED_BACK:'Возврат'};
    for (const row of rows) {
      const box = node('div'); box.className = 'card';
      box.append(node('h4',row.platform+' · '+row.label),node('p',row.state+' · '+
        (row.checked ? new Date(row.checked).toLocaleString('ru') : 'Нет успешной проверки')+
        (row.owner ? ' · продавец '+row.owner : '')));
      const check = node('button','Прочитать профиль и заказы'); check.type = 'button';
      check.addEventListener('click',async()=>{if(!confirm('Прочитать профиль и заказы этого аккаунта?')) return;
        check.disabled=true; accountMessage.textContent='Читаю данные…';
        try { showAccounts(await request({action:'accounts_check',id:row.id,confirm:true})); accountMessage.textContent='Чтение подтверждено.'; }
        catch(err){accountMessage.textContent=err.message; try{showAccounts(await request({action:'accounts_list'}));}catch{}} finally{check.disabled=false;}
      }); box.append(check);
      const polling=node('button',row.polling?'Отключить регулярное чтение':'Включить регулярное чтение'); polling.type='button';
      polling.disabled=!row.polling && (!row.owner || row.state!=='Чтение подтверждено');
      polling.addEventListener('click',async()=>{
        if(!confirm(row.polling?'Отключить чтение этого аккаунта?':'Разрешить регулярное чтение заказов этого аккаунта при запущенной сверке?')) return;
        polling.disabled=true;
        try{showAccounts(await request({action:'accounts_polling',id:row.id,enabled:!row.polling,confirm:true}));
          accountMessage.textContent='Настройка сохранена.';}
        catch(err){accountMessage.textContent=err.message; polling.disabled=false;}
      }); box.append(polling,node('p',row.polling?'Регулярное чтение разрешено':'Регулярное чтение выключено'));
      const list=node('ul'); for(const order of row.orders) list.append(node('li',order.id+' · '+(labels[order.status]||'Статус не подтверждён')));
      box.append(list); accountList.append(box);
    }
  }
  accountForm.addEventListener('submit',async e=>{e.preventDefault();
    if(!confirm('Сохранить новый ключ в диспетчере учётных данных Windows?')) return;
    const value=accountKey.value; accountKey.value=''; const button=accountForm.querySelector('button'); button.disabled=true;
    try {showAccounts(await request({action:'accounts_add',platform:document.querySelector('#seller-account-platform').value,
      label:document.querySelector('#seller-account-label').value,value,confirm:true})); accountForm.reset(); accountMessage.textContent='Аккаунт добавлен. Проверьте чтение.';}
    catch(err){accountMessage.textContent=err.message;} finally{button.disabled=false;}
  });
  const operationsState = document.querySelector('#operations-state');
  let operationsRunning = false;
  let workspaceIsolated = false;
  let supplierData = {};
  let supplierRefresh = {};
  const supplierSource = document.querySelector('#supplier-source');
  const supplierKeyForm = document.querySelector('#supplier-key-form');
  const supplierResult = document.querySelector('#supplier-result');
  function showSupplier() {
    const data = supplierData[supplierSource.value] || {};
    document.querySelector('#supplier-configured').textContent = data.configured ? 'Ключ настроен' : 'Ключ не подключён';
    supplierKeyForm.hidden = workspaceIsolated || data.configured;
    document.querySelector('#supplier-check').disabled = workspaceIsolated || !data.configured;
    const list = document.querySelector('#supplier-offers'); list.replaceChildren();
    supplierResult.textContent = data.result ? 'Прочитано предложений: ' + data.result.count + ' · ' + data.result.currency
      + (data.result.updated ? ' · ' + new Date(data.result.updated).toLocaleString('ru') : '') : '';
    for (const row of (data.result?.offers || []).slice(0,5)) {
      list.append(node('li', row.name + ' · ' + row.price + ' · остаток: ' + (row.stock ?? 'не указан')
        + (row.activation ? ' · требуется активация' : '')));
    }
    showSupplierRefresh();
  }
  function showSupplierRefresh() {
    const state=supplierRefresh[supplierSource.value] || {}, running=!!state.running;
    document.querySelector('#supplier-refresh-state').textContent='Автообновление · ' +
      (state.state || (running ? 'Ожидает обновления' : 'Выключено'));
    document.querySelector('#supplier-refresh-start').disabled=workspaceIsolated || running ||
      !supplierData[supplierSource.value]?.configured || !document.querySelector('#supplier-refresh-confirm').checked;
    document.querySelector('#supplier-refresh-stop').disabled=!running;
    document.querySelector('#supplier-currency').disabled=running;
    document.querySelector('#supplier-refresh-confirm').disabled=running || workspaceIsolated;
  }
  supplierSource.addEventListener('change', () => {
    document.querySelector('#supplier-confirm').checked = false;
    document.querySelector('#supplier-refresh-confirm').checked = false; showSupplier();
  });
  document.querySelector('#supplier-refresh-confirm').addEventListener('change', showSupplierRefresh);
  for (const [id, action] of [['supplier-refresh-start','supplier_refresh_start'],
                              ['supplier-refresh-stop','supplier_refresh_stop']]) {
    document.getElementById(id).addEventListener('click', async () => {
      const source=supplierSource.value, starting=action==='supplier_refresh_start';
      if(starting && (!document.querySelector('#supplier-refresh-confirm').checked ||
          !window.confirm('Разрешить регулярное чтение каталога этого поставщика до закрытия приложения?'))) return;
      const button=document.getElementById(id); button.disabled=true;
      try {
        const response=await request(starting ? {action,source,currency:document.querySelector('#supplier-currency').value,confirm:true}
          : {action,source});
        supplierRefresh=response.supplier_refresh || {};
        document.querySelector('#supplier-refresh-confirm').checked=false;
        showSupplierRefresh();
      } catch(err) {
        showSupplierRefresh(); document.querySelector('#supplier-refresh-state').textContent=err.message;
      }
    });
  }
  supplierKeyForm.addEventListener('submit', async e => {
    e.preventDefault(); const input = document.querySelector('#supplier-key'), value = input.value; input.value = '';
    try { await request({action:'secret', service:supplierSource.value, value}); await refreshOperations(); }
    catch (err) { supplierResult.textContent = err.message; }
  });
  document.querySelector('#supplier-check').addEventListener('click', async () => {
    const confirm = document.querySelector('#supplier-confirm'), button = document.querySelector('#supplier-check');
    if (!confirm.checked) { supplierResult.textContent = 'Подтвердите разрешённый доступ.'; return; }
    button.disabled = true; supplierResult.textContent = 'Читаю каталог…';
    try { showOperations(await request({action:'supplier_read', source:supplierSource.value,
      currency:document.querySelector('#supplier-currency').value, confirm:true})); }
    catch (err) { supplierResult.textContent = err.message; }
    finally { confirm.checked = false; button.disabled = workspaceIsolated || !supplierData[supplierSource.value]?.configured; }
  });
  function showOperations(data) {
    const wasRunning = operationsRunning;
    operationsRunning = data.running;
    supplierData = data.suppliers || {};
    if(data.supplier_refresh) supplierRefresh=data.supplier_refresh;
    showSupplier();
    operationsState.textContent = (data.stopping ? 'Остановка…' : data.running ? 'Чтение запущено' : 'Чтение остановлено')
      + (data.running ? (data.local_processing ? ' · локальная обработка включена' : ' · только чтение') : '')
      + Object.entries(data.states).map(([name, state]) => ' · ' + name + ' — ' + state).join('');
    document.querySelector('#operations-start').disabled = data.running;
    document.querySelector('#operations-stop').disabled = !data.running;
    document.querySelector('#operations-process-local').disabled = data.running;
    if (data.running || wasRunning)
      document.querySelector('#operations-process-local').checked = !!(data.running && data.local_processing);
    const gaps = document.querySelector('#operations-funpay-gaps'); gaps.replaceChildren();
    for (const gap of data.official_gaps || []) {
      const box = node('div'); box.className = 'card';
      box.append(node('h4', 'Пропуск событий FunPay · ' + (accountLabels.get(gap.account) || 'Дополнительный аккаунт')),
        node('p', 'Курсор истёк. Проверьте пропущенные продажи в FunPay вручную. Очередь сохранена. Новый курсор пропустит старые события.'));
      const label = node('label'), reviewed = document.createElement('input'); reviewed.type = 'checkbox';
      label.append(reviewed, document.createTextNode(' Я проверил пропущенные продажи вручную'));
      const reset = node('button', 'Принять новый курсор'); reset.type = 'button'; reset.disabled = true;
      reviewed.addEventListener('change', () => { reset.disabled = data.running || !reviewed.checked; });
      reset.addEventListener('click', async () => {
        if (!reviewed.checked || !window.confirm('Принять текущий конец ленты без загрузки пропущенных событий?')) return;
        reset.disabled = true;
        try { showOperations(await request({action:'operations_funpay_gap', account:gap.account, reviewed:true, confirm:true})); }
        catch (err) { operationsState.textContent = err.message; reset.disabled = false; }
      });
      box.append(label, reset); gaps.append(box);
    }
    const queues = document.querySelector('#operations-queues'); queues.replaceChildren();
    const holds=document.querySelector('#operations-playerok-holds'); holds.replaceChildren();
    const holdReasons={lot_unverified:'Лот не подтверждён',time_unverified:'Время сделки не подтверждено',
      deal_changed:'Данные сделки изменились'};
    for (const [order, reason] of Object.entries(data.playerok_holds || {})) {
      const box=node('div'); box.className='card';
      box.append(node('h4','Playerok · заказ '+order), node('p',holdReasons[reason] || 'Требуется ручная проверка'));
      const retry=node('button','Разрешить повторное чтение'); retry.type='button';
      retry.addEventListener('click',async()=>{
        if(!window.confirm('Вы проверили заказ? Снять локальную блокировку для повторного чтения без выдачи?')) return;
        retry.disabled=true;
        try { await request({action:'operations_playerok_retry',order,confirm:true}); await refreshOperations(); }
        catch(err) { operationsState.textContent=err.message; retry.disabled=false; }
      });
      box.append(retry); holds.append(box);
    }
    for (const [source, q] of Object.entries(data.queues)) {
      queues.append(node('li', source + ' · готовы: ' + q['готово'] + ' · отложены: ' + q['отложено']
        + ' · в работе: ' + q['обрабатывается'] + ' · проверка: ' + q['ручная_проверка'] + ' · завершены: ' + q['завершено']));
    }
    const orders = document.querySelector('#operations-orders'); orders.replaceChildren();
    if (!data.orders.length) orders.append(node('p', 'Сохранённых заказов площадок пока нет.'));
    else {
      const list = node('ul');
      for (const row of data.orders) list.append(node('li', row.source + ' · ' + row.order_id + ' · '
        + row.status_label + (row.conflict ? ' · конфликт лота' : '')));
      orders.append(list);
    }
    const reviews = document.querySelector('#operations-reviews'); reviews.replaceChildren();
    for (const [source, entries] of Object.entries(data.reviews)) {
      for (const entry of entries) {
        const box = node('div'); box.className = 'card';
        box.append(node('p', source + ' · ' + (entry['заказ'] || 'Заказ') + ' · требует проверки'
          + (entry['причина'] ? ' · ' + entry['причина'] : '')));
        if (['order_paid', 'item_paid:paid'].includes(entry['тип'])) {
          const retry = node('button', 'Повторить локальную сверку'); retry.type = 'button';
          retry.addEventListener('click', async () => {
            if (!window.confirm('Повторить проверку оплаты и попытку локального резерва?')) return;
            try { showOperations(await request({action:'operations_retry', source, receipt:entry['номер'], confirm:true})); }
            catch (err) { operationsState.textContent = err.message; }
          }); box.append(retry);
          const order = data.orders.find(r => r.source === source && r.order_id === entry['заказ']
            && r.status === 'paid' && !r.conflict);
          if (order && !workspaceIsolated) {
            const form = node('form'); const fields = {};
            const field = (key, title, type) => {
              const label = node('label', title + ' '), input = node('input');
              input.type = type; input.required = true; label.append(input); form.append(label); fields[key] = input;
            };
            if (source === 'FunPay') { field('seller', 'ID продавца', 'number'); field('item', 'ID проверенного лота', 'text'); }
            field('quantity', 'Подтверждённое число продаж', 'number');
            field('reference', 'Номер независимой проверки', 'text');
            field('confirm', 'Я независимо проверил заказ, лот и количество', 'checkbox');
            const save = node('button', 'Сохранить подтверждение'); save.type = 'submit'; form.append(save);
            form.addEventListener('submit', async e => { e.preventDefault();
              try {
                showOperations(await request({action:'operations_attest', source, order:order.order_id,
                  seller:source === 'FunPay' ? Number(fields.seller.value) : null,
                  item:source === 'FunPay' ? fields.item.value.trim() : order.item_id,
                  quantity:Number(fields.quantity.value), reference:fields.reference.value.trim(),
                  confirm:fields.confirm.checked}));
              } catch (err) { operationsState.textContent = err.message; }
            }); box.append(form);
          }
        }
        reviews.append(box);
      }
    }
  }
  async function refreshOperations() {
    try { showOperations(await request({action:'operations_status'})); }
    catch (err) { operationsState.textContent = err.message; }
  }
  for (const [id, action] of [['operations-start','operations_start'], ['operations-stop','operations_stop'],
                              ['operations-refresh','operations_status']]) {
    document.getElementById(id).addEventListener('click', async () => {
      const processLocal = document.querySelector('#operations-process-local').checked;
      if (action === 'operations_start' && !window.confirm(processLocal ?
        'Запустить чтение и локальную обработку заказов? Проверка может читать ASF IPC и инвентари Steam. Выдача и обмены выключены.' :
        'Запустить регулярное чтение без локального резервирования?')) return;
      try { showOperations(await request(action === 'operations_start' ? {action, confirm:true, process_local:processLocal} : {action})); }
      catch (err) { operationsState.textContent = err.message; }
    });
  }
  for (const [id, step] of [['operations-seed','seed'], ['operations-process','process'], ['operations-deliver','deliver']]) {
    document.getElementById(id).addEventListener('click', async () => {
      const result = document.querySelector('#operations-test-result');
      const buttons = ['operations-seed','operations-process','operations-deliver'].map(id => document.getElementById(id));
      if (buttons.some(button => button.disabled)) return;
      buttons.forEach(button => { button.disabled = true; });
      try {
        const data = await request({action:'sandbox_queue', step});
        result.textContent = 'Готовы: ' + data.queue['готово'] + ' · завершены: ' + data.queue['завершено']
          + ' · резерв: ' + (data.delivered ? 'использован' : data.reserved ? 'создан' : 'нет')
          + (data.delivered ? ' · синтетическая выдача и учёт подтверждены' : '');
        document.dispatchEvent(new Event('seller-data-changed'));
        await refreshOperations();
      } catch (err) { result.textContent = err.message; }
      finally { buttons.forEach(button => { button.disabled = false; }); }
    });
  }
  const links = document.querySelector('#operations-links');
  for (const [title, page] of [['Каталог','каталог'], ['Лоты','лоты'], ['Цены','цены'], ['Поставщики','поставщики'],
                                ['Steam / ASF','steam-asf-система'], ['Очередь','очереди']]) {
    const link = node('a', title); link.href = '#раздел-' + page;
    link.addEventListener('click', e => { e.preventDefault(); activateDashboardPage('раздел-' + page, true); });
    links.append(link, document.createTextNode(' · '));
  }
  setInterval(() => { if ((operationsRunning || Object.values(supplierRefresh).some(s=>s.running)) && !document.hidden) {
    void refreshOperations(); if(operationsRunning && !workspaceIsolated) void request({action:'accounts_list'}).then(showAccounts).catch(()=>{});
  } }, 15000);
  function node(tag, text) { const el = document.createElement(tag); if (text) el.textContent = text; return el; }
  function render(data) {
    workspaceIsolated = data.isolated;
    if(data.supplier_refresh) { supplierRefresh=data.supplier_refresh; showSupplierRefresh(); }
    document.querySelector('#operations-sandbox').hidden = !data.isolated;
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
    const officialReady = !data.isolated && !!data.services.find(s => s.id === 'funpay_official')?.configured;
    document.querySelector('#workspace-funpay-official-catalog').disabled = !officialReady;
    document.querySelector('#workspace-funpay-official-order button').disabled = !officialReady;
    for (const id of ['workspace-playerok-orders', 'workspace-playerok-chats']) {
      document.getElementById(id).disabled = data.isolated || !data.services.find(s => s.id === 'playerok').configured;
    }
    profile.textContent = (data.isolated ? 'Тестовый профиль · ' : 'Рабочий профиль · ') + data.profile;
    services.replaceChildren();
    for (const service of data.services) {
      const box = node('div'); box.className = 'card';
      box.append(node('h4', service.title), node('p', service.state), node('p', help[service.id]));
      const message = node('p'); message.setAttribute('role','status');
    if (['telegram','funpay','funpay_official','playerok'].includes(service.id)) {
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
        if (service.id === 'funpay_official' && service.configured && !data.isolated) {
          const form = node('form'), label = node('label', 'Новая сессия FunPay ');
          const input = node('input'); input.type = 'password'; input.autocomplete = 'off'; input.required = true;
          input.maxLength = 2048; label.append(input);
          const replace = node('button', 'Заменить сессию в Windows'); replace.type = 'submit'; form.append(label, replace);
          form.addEventListener('submit', async e => { e.preventDefault();
            if (!window.confirm('Проверить новую сессию FunPay и заменить запись в Windows при успешной проверке?')) return;
            const value = input.value; input.value = ''; replace.disabled = true;
            try { await request({action:'replace_funpay_session', value, confirm:true}); render(await request()); }
            catch (err) { message.textContent = err.message; } finally { replace.disabled = false; }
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
  let officialGames = [], officialPage = 0;
  const officialSearch = document.querySelector('#workspace-funpay-search');
  function showOfficialCatalog() {
    const query = officialSearch.value.trim().toLocaleLowerCase('ru');
    const matches = officialGames.flatMap(game => {
      const sections = game.sections.filter(section => !query ||
        [game.name, game.game_id, section.name, section.local_id].join(' ').toLocaleLowerCase('ru').includes(query));
      return sections.map(section => ({game, section}));
    });
    const pageSize = 50, pages = Math.max(1, Math.ceil(matches.length / pageSize));
    officialPage = Math.max(0, Math.min(officialPage, pages - 1));
    const list = document.querySelector('#workspace-funpay-games'); list.replaceChildren();
    for (const {game, section} of matches.slice(officialPage * pageSize, (officialPage + 1) * pageSize)) {
      list.append(node('li', game.name + ' · ' + section.name + ' · ' + section.type_id + '/' + section.local_id));
    }
    document.querySelector('#workspace-funpay-page').textContent =
      (officialPage + 1) + ' / ' + pages + ' · разделов: ' + matches.length;
    document.querySelector('#workspace-funpay-prev').disabled = officialPage === 0;
    document.querySelector('#workspace-funpay-next').disabled = officialPage + 1 >= pages;
  }
  officialSearch.addEventListener('input', () => { officialPage = 0; showOfficialCatalog(); });
  document.querySelector('#workspace-funpay-prev').addEventListener('click', () => { officialPage--; showOfficialCatalog(); });
  document.querySelector('#workspace-funpay-next').addEventListener('click', () => { officialPage++; showOfficialCatalog(); });
  document.querySelector('#workspace-funpay-official-catalog').addEventListener('click', async e => {
    const button = e.currentTarget; button.disabled = true; marketStatus.textContent = 'Читаю каталог FunPay…';
    try { const data = await request({action:'market_read', operation:'funpay_official_catalog'});
      officialGames = data.games; officialPage = 0; officialSearch.value = '';
      document.querySelector('#workspace-funpay-catalog').hidden = false; showOfficialCatalog();
      marketStatus.textContent = 'Каталог прочитан · игр: ' + officialGames.length;
    } catch (err) { marketStatus.textContent = err.message; } finally { button.disabled = false; }
  });
  document.querySelector('#workspace-funpay-official-order').addEventListener('submit', async e => {
    e.preventDefault(); const button = e.currentTarget.querySelector('button'); button.disabled = true;
    marketResults.replaceChildren(); marketStatus.textContent = 'Читаю заказ FunPay…';
    try { const row = await request({action:'market_read', operation:'funpay_official_order',
      identity:document.querySelector('#workspace-funpay-order-id').value.trim()});
      marketResults.append(node('li', row.order_uid + ' · ' + row.status + ' · ' + row.amount + ' ' + row.currency +
        ' · количество: ' + (row.quantity ?? 'не указано'))); marketStatus.textContent = 'Заказ прочитан.';
    } catch (err) { marketStatus.textContent = err.message; } finally { button.disabled = false; }
  });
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
    try { const data = await request(); render(data); document.querySelector('#seller-accounts').hidden=data.isolated;
      if(!data.isolated) showAccounts(await request({action:'accounts_list'}));
      await refreshOperations();
      if (!location.hash) document.querySelector('nav a[href="#рабочий-стол"]')?.click();
    } catch (err) { profile.textContent = err.message; }
  }
  void start();
})();
"""
