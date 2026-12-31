"""Переписка через разрешённое чтение рабочего профиля."""
PAGE = """
<section class="страница" data-page="seller-messages" hidden>
  <h2 id="seller-messages">Переписка</h2>
  <div class="card">
    <h3>Чаты Playerok</h3>
    <p>Чтение выполняется по запросу. Сообщения покупателям из этого окна не отправляются.</p>
    <button id="seller-chat-load" type="button">Прочитать список чатов</button>
    <label>Чат <select id="seller-chat-select" disabled><option value="">Сначала загрузите чаты</option></select></label>
    <button id="seller-chat-read" type="button" disabled>Прочитать сообщения</button>
    <p id="seller-chat-status" role="status" aria-live="polite"></p>
    <ul id="seller-chat-messages"></ul>
  </div>
  <div class="card">
    <h3>FunPay</h3>
    <p>Список чатов через официальный API здесь недоступен. Старое подключение не используется.</p>
    <a href="#подключение-магазина">Открыть настройки подключений</a>
  </div>
</section>
<style>
[data-page="seller-messages"] > h2{position:static;width:auto;height:auto;margin:18px 0 8px;overflow:visible;clip:auto;white-space:normal;scroll-margin-top:155px}
</style>
"""
SCRIPT = r"""
(() => {
  const load = document.querySelector('#seller-chat-load');
  if (!load) return;
  const select = document.querySelector('#seller-chat-select');
  const read = document.querySelector('#seller-chat-read');
  const status = document.querySelector('#seller-chat-status');
  const list = document.querySelector('#seller-chat-messages');
  async function request(operation, identity) {
    const response = await fetch('/api/workspace', {method:'POST', cache:'no-store',
      headers:{Authorization:'Bearer ' + document.querySelector('#токен').value.trim(), 'Content-Type':'application/json'},
      body:JSON.stringify({action:'market_read', operation, ...(identity ? {identity} : {})})});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Чтение не выполнено.');
    return result;
  }
  load.onclick = async () => {
    load.disabled = true; read.disabled = true; select.disabled = true; list.replaceChildren();
    status.textContent = 'Читаем список…';
    try {
      const result = await request('playerok_chats');
      select.replaceChildren(new Option('Выберите чат', ''));
      for (const chat of result['чаты']) select.add(new Option(chat['заголовок'], chat['чат_id']));
      select.disabled = !result['чаты'].length;
      status.textContent = select.disabled ? 'Список пуст.' : 'Список прочитан.';
    } catch (e) { status.textContent = e.message; }
    finally { load.disabled = false; }
  };
  select.onchange = () => { read.disabled = !select.value; };
  read.onclick = async () => {
    read.disabled = true; list.replaceChildren(); status.textContent = 'Читаем сообщения…';
    try {
      const result = await request('playerok_messages', select.value);
      for (const message of result['сообщения']) {
        const item = document.createElement('li');
        item.textContent = message['отправитель'] + ' · ' + message['текст']; list.append(item);
      }
      status.textContent = list.children.length ? 'Сообщения прочитаны.' : 'Сообщений нет.';
    } catch (e) { status.textContent = e.message; }
    finally { read.disabled = !select.value; }
  };
})();
"""
