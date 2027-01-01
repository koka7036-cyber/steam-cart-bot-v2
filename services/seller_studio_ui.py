"""Навигация и локальная студия продавца."""
import re


PAGE = """
<section class="страница" data-page="рабочий-стол" hidden>
  <h2 id="рабочий-стол">Главная</h2>
  <p>Продажи, склад и состояние подключений. Данные берутся из текущего профиля.</p>
  <p id="studio-overview-status" role="status" aria-live="polite">Загружаем локальный снимок…</p>
  <div id="studio-overview" class="studio-grid"></div>
  <p><a href="#подключение-магазина">Настроить аккаунты и сверку</a> ·
  <a href="#студия-лотов">Открыть студию лотов</a></p>
</section>
<section class="страница" data-page="студия-лотов" hidden>
  <h2 id="студия-лотов">Студия лотов</h2>
  <p id="studio-snapshot-status" role="status" aria-live="polite">Загружаем локальный снимок…</p>
  <p>Выберите товар, проверьте расчёт и сохраните локальное предложение. Публикация и изменение лотов на площадках отключены.</p>
  <div class="card">
    <h3>Источник и привязка</h3>
    <p><a href="#подключение-магазина">Настроить поставщиков</a> · <button id="studio-refresh" type="button">Обновить список</button></p>
    <label>Источник <select id="studio-source"><option value="local">Локальный каталог</option><option value="gengine">G-Engine</option><option value="littlefox">LittleFox</option></select></label>
    <p id="studio-source-status" role="status"></p>
    <div id="studio-read-controls" hidden>
      <label>Валюта каталога <select id="studio-currency"><option value="RUB">RUB</option><option value="USD">USD</option></select></label>
      <label><input id="studio-read-confirm" type="checkbox"> Доступ к API поставщика разрешён</label>
      <button id="studio-read" type="button" disabled>Прочитать каталог поставщика</button>
    </div>
    <div class="studio-grid">
      <label>Поиск товара <input id="studio-search" type="search" placeholder="Название или ID товара"></label>
      <label>Наличие <select id="studio-stock-filter"><option value="all">Все товары</option><option value="available">Есть в наличии</option><option value="empty">Нет в наличии</option><option value="unknown">Неизвестно</option></select></label>
      <label>Сортировка <select id="studio-sort"><option value="name">По названию</option><option value="price">По цене</option><option value="stock">По остатку</option></select></label>
    </div>
    <div class="studio-table"><table><thead><tr><th>Товар</th><th>Цена</th><th>Остаток</th><th>Выбор</th></tr></thead><tbody id="studio-rows"></tbody></table></div>
    <p id="studio-count" role="status"></p>
    <button id="studio-more" type="button" hidden>Показать ещё</button>
    <label>Товар <select id="studio-offer"></select></label>
    <p id="studio-offer-info" role="status"></p>
    <label>Собственный лот из локальных привязок <select id="studio-lot"></select></label>
    <button id="studio-check-lot" type="button" disabled>Проверить выбранный лот на площадке</button>
    <p id="studio-lot-status" role="status">Проверка выполняет только чтение.</p>
    <p>В списке доступны только локально привязанные лоты. Выбор сохраняется в предложении. Действующая привязка не изменяется.</p>
  </div>
  <form id="studio-form" class="card">
    <h3>Расчёт и черновик</h3>
    <label>Название <input id="studio-name" maxlength="160" required></label>
    <label>Описание <textarea id="studio-description" maxlength="2000" required></textarea></label>
    <label>Способ выдачи черновика <select id="studio-method"><option value="key">Цифровой ключ</option><option value="digital_material">Цифровой материал</option><option value="instructions">Инструкции</option><option value="steam_trade">Steam / ASF</option><option value="manual">Вручную</option></select></label>
    <div class="studio-grid">
      <label>Цена продажи за единицу <span id="studio-price-currency">Выберите товар</span><input id="studio-price" inputmode="decimal" required></label>
      <label>Комиссия площадки, % <input id="studio-fee" placeholder="Укажите комиссию" required></label>
      <label>Минимальная маржа, % <input id="studio-margin" value="10" required></label>
      <label>Количество продаж <input id="studio-quantity" type="number" min="1" max="100000" value="1" required></label>
    </div>
    <button type="submit">Рассчитать и проверить</button>
    <p id="studio-preview" role="status"></p>
    <button id="studio-save" type="button" disabled>Сохранить в локальную очередь</button>
  </form>
  <form id="studio-binding" class="card">
    <h3>Локальная привязка цифрового товара</h3>
    <p>Меняет только локальное соответствие. Проверьте владельца лота и количество на площадке. Публикация и выдача отключены.</p>
    <label>Активный цифровой товар <select id="studio-binding-product"></select></label>
    <label>Площадка <select id="studio-binding-platform"><option>FunPay</option><option>Playerok</option></select></label>
    <label>Лот из локальных привязок <select id="studio-binding-lot"></select></label>
    <label id="studio-binding-manual">Идентификатор лота, если его нет в списке <input id="studio-binding-id" maxlength="128"></label>
    <label>Единиц на продажу <input id="studio-binding-units" type="number" min="1" max="100000" value="1" required></label>
    <button id="studio-binding-read" type="button">Проверить локальное соответствие</button>
    <p id="studio-binding-status" role="status"></p>
    <button id="studio-binding-save" type="button" disabled>Сохранить локальную привязку</button>
  </form>
  <div class="card"><h3>Очередь предложений</h3><div id="studio-queue"></div></div>
  <div class="card"><h3>Подготовленные изменения лотов</h3>
    <p>Проверяйте площадку, цену и количество. Внешнее выполнение отключено. В тестовом профиле доступна имитация для синтетического лота.</p>
    <div id="studio-actions"></div>
  </div>
</section>
<template id="studio-finance-template">
  <form id="studio-finance-confirm" class="card">
    <h3>Подтвердить продажу в учёте</h3>
    <p>Запишите фактические суммы из подтверждённых документов. Запись ведётся локально и не меняет заказ на площадке.</p>
    <div class="studio-grid">
      <label>Площадка <select name="platform" required><option value="">Выберите площадку</option><option>FunPay</option><option>Playerok</option></select></label>
      <label>Номер заказа <input name="order_id" maxlength="128" required></label>
      <label>Товар подтверждённого заказа <select name="product" id="studio-finance-product" required><option value="">Выберите локальный товар</option></select></label>
      <label>Валюта <select name="currency" required><option value="">Выберите валюту</option><option>RUB</option><option>USD</option></select></label>
      <label>Выручка <input name="revenue" inputmode="decimal" required></label>
      <label>Себестоимость <input name="cost" inputmode="decimal" required></label>
      <label>Комиссия <input name="commission" inputmode="decimal" required></label>
      <label>Возвраты <input name="refunds" inputmode="decimal" required></label>
      <label>Прочие расходы <input name="expenses" inputmode="decimal" required></label>
      <label>Номер подтверждения <input name="evidence" maxlength="128" required placeholder="Без персональных данных и ключей"></label>
    </div>
    <p>Укажите 0 для отсутствующих расходов, комиссий или возвратов.</p>
    <button type="submit">Подтвердить и записать</button>
    <p id="studio-finance-result" role="status"></p>
  </form>
</template>
<style>
#studio-form,#studio-binding,#studio-finance-confirm{grid-template-columns:minmax(0,1fr);align-items:start}
#studio-form > button,#studio-binding > button,#studio-finance-confirm > button{justify-self:start}
#studio-form .studio-grid,#studio-finance-confirm .studio-grid{width:100%}
.studio-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(220px,100%),1fr));gap:12px}
.studio-tile{padding:14px;border:1px solid var(--border,#667085);border-radius:12px}
#studio-form label:has(input),#studio-form label:has(textarea),[data-page="студия-лотов"] label{display:grid;gap:6px;margin:10px 0}
#studio-finance-confirm label{display:grid;gap:6px;margin:8px 0;min-width:0}
#studio-finance-confirm input,#studio-finance-confirm select{width:100%;min-width:0}
[data-page="студия-лотов"] select,[data-page="студия-лотов"] input,[data-page="студия-лотов"] textarea{width:100%;min-width:0}
#studio-read-controls label:has(input[type="checkbox"]){display:flex;align-items:center}
#studio-read-controls input[type="checkbox"]{width:auto}
#studio-queue .studio-tile{margin:8px 0}
.studio-table{overflow:auto;max-height:300px}.studio-table table{width:100%;border-collapse:collapse}
.studio-table th,.studio-table td{text-align:left;padding:8px;border-bottom:1px solid var(--border,#667085)}
.studio-table tr[data-selected="true"]{outline:2px solid currentColor;outline-offset:-2px}
.studio-table th{position:sticky;top:0;background:var(--card,#242424)}
</style>
<style>
 #studio-overview-status[data-state="error"],#studio-snapshot-status[data-state="error"]{color:var(--text,#eee);border-left:3px solid #e6a14b;padding:8px 12px;background:rgba(230,161,75,.12)}
 #studio-binding-manual[hidden]{display:none!important}
body[data-workspace] nav [data-nav-group="основное"] > .группа-переключатель{display:none}
body[data-workspace] nav [data-nav-group="основное"]{margin:8px 0 16px}
body[data-workspace] nav [data-nav-group="основное"] .группа-ссылки{gap:2px}
body[data-workspace] nav a:focus-visible,body[data-workspace] nav button:focus-visible{outline:2px solid var(--акцент);outline-offset:2px}
@media(max-width:760px){
  body[data-workspace] nav[aria-label="Основная навигация"]{position:sticky;top:0;gap:4px;padding:5px 10px}
  body[data-workspace] nav [data-nav-group="основное"]{display:block;margin:0;min-width:0}
  body[data-workspace] nav [data-nav-group="основное"] .группа-ссылки,
  body[data-workspace] nav [data-nav-group="основное"][data-mobile-singleton] .группа-ссылки{
    display:flex;flex-wrap:nowrap;overflow-x:auto;gap:4px;padding:3px 2px 6px;scrollbar-width:thin
  }
  body[data-workspace] nav [data-nav-group="основное"] .группа-ссылки a{flex:0 0 auto;white-space:nowrap}
  body[data-workspace] nav .выбор-мобильной-группы{order:2;min-height:32px}
  body[data-workspace] nav [data-nav-group]:not([data-nav-group="основное"]){order:3}
}
</style>
"""

_GROUPS = (
    ("подключения", "Подключения и обзор", ("подключение-магазина", "сводка")),
    ("аккаунты", "Аккаунты", ("раздел-funpay", "раздел-playerok", "раздел-steam", "раздел-steam-аккаунты", "раздел-steam-asf-система")),
    ("товары", "Каталог и цены", ("студия-лотов", "раздел-каталог", "раздел-лоты", "раздел-цены")),
    ("заказы", "Очереди", ("раздел-заказы", "раздел-очереди")),
    ("склад", "Склад", ("раздел-склад",)),
    ("поставщики", "Поставщики", ("раздел-поставщики", "раздел-модули")),
    ("общение", "Чаты и уведомления", ("раздел-сообщения",)),
    ("финансы", "Аналитика", ("раздел-финансы", "раздел-аналитика")),
    ("настройки", "Система", ("раздел-настройки", "раздел-автоматизация", "раздел-журналы", "раздел-система")),
)

_PRIMARY = (
    ("рабочий-стол", "Главная", "M3 10 12 3l9 7M5 9v12h14V9M9 21v-7h6v7"),
    ("студия-лотов", "Товары и лоты", "m12 3 9 5-9 5-9-5 9-5ZM3 12l9 5 9-5M3 16l9 5 9-5"),
    ("раздел-заказы", "Заказы", "M7 3h8l4 4v14H7zM15 3v5h4M10 12h6M10 16h6"),
    ("seller-messages", "Переписка", "M4 5h16v12H9l-5 3V5ZM8 9h8M8 13h5"),
    ("раздел-склад", "Склад", "M3 7l9-4 9 4-9 4-9-4ZM3 7v10l9 4 9-4V7M12 11v10"),
    ("раздел-финансы", "Финансы", "M4 20V4M4 20h17M8 16v-5M13 16V8M18 16V5"),
    ("seller-plugins", "Плагины", "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z"),
    ("раздел-настройки", "Настройки", "M12 3v3M12 18v3M3 12h3M18 12h3M5.5 5.5l2 2m9 9 2 2M18.5 5.5l-2 2m-9 9-2 2M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z"),
)


def workspace_navigation(page):
    """Перегруппировать существующие ссылки, сохранив доступ к остальным разделам."""
    match = re.search(r'<nav aria-label="Основная навигация" hidden>.*?</nav>', page, re.S)
    if not match:
        return page
    nav = match.group()
    links = {m.group(1): m.group() for m in re.finditer(r'<a href="#([^"]+)"[^>]*>.*?</a>', nav, re.S)}
    def primary_link(key, title, icon):
        existing = links.pop(key, "")
        svg = re.search(r'<svg\b.*?</svg>', existing, re.S)
        icon_html = (svg.group() if svg else
                     '<svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24">'
                     f'<path d="{icon}"/></svg>')
        return (f'<a href="#{key}" aria-label="{title}" title="{title}">{icon_html}'
                f'<span class="название-ссылки">{title}</span></a>')

    def group_html(key, label, anchors):
        return (f'<section class="группа" data-nav-group="{key}" data-group-label="{label}" aria-label="{label}">'
                f'<button class="группа-переключатель" type="button" aria-expanded="true" '
                f'aria-controls="содержимое-группы-{key}" aria-label="Свернуть группу {label}">'
                f'<span class="группа-заголовок">{label}</span><svg class="стрелка-группы" '
                'aria-hidden="true" viewBox="0 0 16 16"><path d="m5 3 5 5-5 5"/></svg></button>'
                f'<div class="группа-ссылки" id="содержимое-группы-{key}">'
                + "".join(anchors) + '</div></section>')

    groups = [group_html("основное", "Разделы магазина", [primary_link(*entry) for entry in _PRIMARY])]
    for key, label, keys in (*_GROUPS, ("прочее", "Дополнительные разделы", tuple(links))):
        anchors = [links.pop(k) for k in keys if k in links]
        if not anchors:
            continue
        groups.append(group_html(key, label, anchors))
    brand = nav[:nav.index('<section class="группа"')]
    replacement = brand + "".join(groups) + '<span class="подсказка-прокрутки-навигации" aria-hidden="true" hidden>›</span></nav>'
    return page[:match.start()] + replacement + page[match.end():]


SCRIPT = r"""
(() => {
  const $ = id => document.getElementById('studio-' + id);
  const make = (tag, text) => {const e=document.createElement(tag); e.textContent=text; return e;};
  async function api(action, extra={}) {
    const r=await fetch('/api/workspace',{method:'POST',headers:{Authorization:'Bearer '+document.querySelector('#токен').value.trim(),
      'Content-Type':'application/json'},body:JSON.stringify({action,...extra})});
    const d=await r.json(); if(!r.ok) throw Error(d.error || 'Операция недоступна'); return d;
  }
  const financeTemplate=$('finance-template'), financePage=document.querySelector('[data-page="раздел-финансы"]');
  if(financeTemplate && financePage){
    const form=financeTemplate.content.firstElementChild.cloneNode(true);
    financePage.append(form);
    form.addEventListener('submit',async e=>{
      e.preventDefault();
      const data=Object.fromEntries(new FormData(form).entries()), result=$('finance-result');
      for(const field of ['revenue','cost','commission','refunds','expenses']){
        data[field]=data[field].trim().replace(',','.');
        if(!/^\d+(\.\d{1,2})?$/.test(data[field])){
          result.textContent='Укажите неотрицательные суммы с точностью до двух знаков.'; return;
        }
      }
      if(!window.confirm('Записать подтверждённую продажу в локальный финансовый учёт?')) return;
      const button=form.querySelector('button'); button.disabled=true;
      try{await api('finance_confirm',{data,confirm:true}); form.reset();
        result.textContent='Продажа записана в локальный учёт.'; }
      catch(err){result.textContent=err.message;}
      finally{button.disabled=false;}
    });
  }
  let sources={}, supplierStates={}, last=null, limit=30, bindingRevision=null, refreshRequest=0, lotRequest=0, previewRequest=0, bindingRequest=0;
  let readPending=false, autoName='', refreshing=false, queueSignature='', actionsSignature='', hasSnapshot=false;
  function snapshotStatus(message, state='ok'){
    $('overview-status').textContent=message;
    $('snapshot-status').textContent=message;
    $('overview-status').dataset.state=state;
    $('snapshot-status').dataset.state=state;
  }
  function resetLot(){++lotRequest; const lot=(sources.lots||[]).find(x=>x.id===$('lot').value);
    $('check-lot').disabled=!lot||sources.isolated||lot.platform==='FunPay'; $('lot-status').textContent=sources.isolated ?
      'В тестовом профиле обращения к площадкам отключены.' : lot?.platform==='FunPay' ?
      'Чтение лота по ID через официальный API FunPay здесь недоступно.' : 'Проверка выполняет только чтение.';}
  function invalidate(){++previewRequest; last=null; $('save').disabled=true; $('preview').textContent='';}
  function options(select, rows, placeholder) {
    select.replaceChildren(new Option(placeholder,''), ...rows.map(x=>new Option(x.name,x.id)));
  }
  function offers() {
    const source=$('source').value, q=$('search').value.toLocaleLowerCase('ru');
    const rows=source==='local' ? (sources.local||[]) : (sources.suppliers?.[source]?.offers||[]).map(x=>({...x,currency:sources.suppliers[source].currency}));
    const sort=$('sort').value, stock=$('stock-filter').value;
    const availability=x=>x.stock_unlimited===true || (x.stock!=null && x.stock>0) ? 'available' :
      x.stock===0 ? 'empty' : 'unknown';
    return rows.filter(x=>(x.name+' '+x.id).toLocaleLowerCase('ru').includes(q) &&
      (stock==='all'||availability(x)===stock)).sort((a,b)=>
      sort==='price' ? (a.price==null?Infinity:Number(a.price))-(b.price==null?Infinity:Number(b.price)) :
      sort==='stock' ? (b.stock_unlimited?Infinity:(b.stock??-1))-(a.stock_unlimited?Infinity:(a.stock??-1)) : a.name.localeCompare(b.name,'ru'));
  }
  function sourceStatus(){
    const source=$('source').value, result=sources.suppliers?.[source], state=supplierStates[source];
    const age=result ? Date.now()-Date.parse(result.updated) : NaN;
    $('read-controls').hidden=source==='local';
    $('read').disabled=source==='local'||sources.isolated||!state?.configured||!$('read-confirm').checked||readPending;
    $('source-status').textContent=source==='local' ? 'Локальный каталог · товаров: '+(sources.local||[]).length :
      (sources.isolated?'Тестовый профиль · внешнее чтение отключено. ':state?.configured?'Ключ настроен. ':'Ключ не подключён. Настройте поставщика выше. ')+
      (result?'Последнее чтение: '+result.updated+' · предложений: '+result.count+
        (!Number.isFinite(age)||age>900000?' · Данные устарели, прочитайте каталог заново.':''):'Каталог ещё не прочитан.');
  }
  function choose(fill=false){
    const row=offers().find(x=>x.id===$('offer').value);
    $('price-currency').textContent=row?.currency ?
      '· '+row.currency+' — без конвертации' : '· сначала выберите товар';
    for (const tr of $('rows').children) tr.dataset.selected=String(tr.dataset.offer===$('offer').value);
    $('offer-info').textContent=row ? row.price+' '+row.currency+' · остаток '+(row.stock_unlimited===true?'без ограничений':(row.stock??'неизвестен'))+
      ' · '+($('source').value==='local'?'локальный каталог':sources.suppliers[$('source').value].updated) :
      'Выберите товар. Для поставщика сначала прочитайте каталог.';
    if(fill && row){
      if(!$('name').value || $('name').value===autoName){$('name').value=row.name; autoName=row.name;}
      const source=$('source').value, supplier={gengine:'G-Engine',littlefox:'LittleFox'}[source];
      const product=source==='local'?row:(sources.local||[]).find(p=>p.source===supplier&&p.source_product_id===row.id);
      const lots=(sources.lots||[]).filter(l=>l.product_id===product?.id);
      $('lot').value=lots.length===1?lots[0].id:''; resetLot();
    }
    invalidate();
  }
  function table(){
    const rows=offers(), body=$('rows'); body.replaceChildren();
    for(const row of rows.slice(0,limit)){
      const tr=make('tr',''); tr.dataset.offer=row.id; tr.dataset.selected=String(row.id===$('offer').value);
      tr.append(make('td',row.name+' · '+row.id),make('td',row.price==null?'Неизвестна':row.price+' '+row.currency),make('td',row.stock_unlimited===true?'Без ограничений':(row.stock??'Неизвестен')));
      const cell=make('td',''), b=make('button','Выбрать'); b.type='button';
      b.setAttribute('aria-label','Выбрать: '+row.name);
      b.onclick=()=>{$('offer').value=row.id; choose(true);}; cell.append(b); tr.append(cell); body.append(tr);
    }
    $('count').textContent=rows.length?'Показано '+Math.min(limit,rows.length)+' из '+rows.length:
      ($('search').value||$('stock-filter').value!=='all'?'Ничего не найдено. Измените запрос или фильтр.':'Каталог пуст или ещё не прочитан.');
    $('more').hidden=rows.length<=limit;
  }
  function filter(){
    limit=30;
    const selected=$('offer').value, lot=$('lot').value, rows=offers();
    options($('offer'),rows,'Выберите товар');
    const retained=!!selected && rows.some(row=>row.id===selected);
    if(retained) $('offer').value=selected;
    else { $('lot').value=''; resetLot(); }
    table(); choose();
    if(retained) $('lot').value=lot;
  }
  function bindingOptions(){
    options($('binding-product'),(sources.local||[]).filter(p=>p.bindable),'Выберите товар');
    bindingLots();
  }
  function bindingLots(){
    const platform=$('binding-platform').value;
    options($('binding-lot'),(sources.lots||[]).filter(l=>l.id.endsWith(':'+platform)).map(l=>({id:l.id.split(':').slice(0,-1).join(':'),name:l.name})),'Указать вручную');
    bindingClear();
  }
  function bindingControls(){
    const manual=!$('binding-lot').value;
    $('binding-manual').hidden=!manual;
    $('binding-id').disabled=!manual;
    const d=bindingData();
    $('binding-read').disabled=!d.product || !d.listing || !Number.isInteger(d.units) || d.units<1 || d.units>100000;
  }
  function bindingClear(){++bindingRequest; bindingRevision=null; $('binding-save').disabled=true; $('binding-status').textContent=''; bindingControls();}
  function bindingData(){
    const chosen=$('binding-lot').value, platform=$('binding-platform').value;
    const lot=chosen ? (sources.lots||[]).find(l=>l.id===chosen+':'+platform)?.listing : $('binding-id').value.trim();
    return {platform,product:$('binding-product').value,listing:lot||'',units:Number($('binding-units').value)};
  }
  function bindingSnapshot(){
    const data=bindingData();
    return JSON.stringify({data,product:(sources.local||[]).find(p=>p.id===data.product),
      lot:(sources.lots||[]).find(l=>l.platform===data.platform && String(l.listing)===String(data.listing))});
  }
  function decimal(id){return $(id).value.trim().replace(',','.');}
  function data(){return {source:$('source').value,offer:$('offer').value,lot:$('lot').value,name:$('name').value.trim(),
    description:$('description').value.trim(),price:decimal('price'),fee:decimal('fee'),margin:decimal('margin'),
    quantity:Number($('quantity').value),method:$('method').value};}
  function queue(rows){
    queueSignature=JSON.stringify(rows);
    const box=$('queue'); box.replaceChildren();
    if(!rows.length) box.append(make('p','Предложений пока нет.'));
    for(const row of rows){
      const card=make('div',''); card.className='studio-tile';
      card.append(make('strong',row.preview.input.name+' · '+({pending:'Ожидает',paused:'Пауза',applied:'Создан локальный черновик'}[row.state]||row.state)));
      card.append(make('p',row.created+' · '+row.preview.input.price+' '+row.preview.offer.currency));
      for(const w of row.preview.warnings) card.append(make('p',w));
      if(row.state==='pending'){
        const b=make('button','Создать отдельный локальный черновик'); b.type='button';
        b.onclick=async()=>{if(!confirm('Создать неактивный товар в локальном каталоге?'))return;
          b.disabled=true; try{queue(await api('studio_apply',{id:row.id,confirm:true}));}
          catch(e){card.append(make('p',e.message)); b.disabled=false;}}; card.append(b);
        if(row.preview.lot && !row.preview.warnings.length){
          const prepare=make('button','Подготовить изменение цены и остатка'); prepare.type='button';
          prepare.onclick=async()=>{if(!confirm('Подготовить предложение для локальной проверки? Внешних изменений не будет.'))return;
            prepare.disabled=true; try{actions(await api('studio_listing_prepare',{id:row.id,confirm:true}));}
            catch(e){card.append(make('p',e.message));} finally{prepare.disabled=false;}}; card.append(prepare);
        }
      }
      box.append(card);
    }
  }
  function actions(rows){
    actionsSignature=JSON.stringify(rows);
    const box=document.querySelector('#studio-actions'); box.replaceChildren();
    if(!rows.length) box.append(make('p','Подготовленных изменений пока нет.'));
    for(const row of rows){
      const p=row.payload, card=make('div',''); card.className='studio-tile';
      card.append(make('strong',p.platform+' · лот '+p.listing),
        make('p',p.price+' '+p.currency+' · количество '+p.quantity),
        make('p',row.state==='simulated'?'Имитация выполнена · '+row.receipt:'Подготовлено · владение лотом не подтверждено'));
      if(sources.isolated && row.state==='prepared'){
        const run=make('button','Подтвердить имитацию изменения'); run.type='button';
        run.onclick=async()=>{if(!confirm('Изменить только синтетический тестовый лот?'))return;
          run.disabled=true; try{actions(await api('studio_listing_sandbox',{id:row.id,confirm:true}));}
          catch(e){card.append(make('p',e.message)); run.disabled=false;}}; card.append(run);
      }
      box.append(card);
    }
  }
  async function refresh(background=false){
    if(background && refreshing) return;
    refreshing=true;
    const request=++refreshRequest;
    try {
      const result=await api('studio_status');
      if(request!==refreshRequest) return;
      snapshotStatus('Локальный снимок обновлён · '+new Date().toLocaleTimeString('ru-RU'));
      const changed=JSON.stringify(sources)!==JSON.stringify(result.sources);
      supplierStates=result.operations.suppliers||{};
      if(!background || changed){
        const previousBinding=bindingSnapshot(), previousRevision=bindingRevision,
          previousBindingText=$('binding-status').textContent;
        const selected={lot:$('lot').value,offer:$('offer').value,product:$('binding-product').value,
          listing:$('binding-lot').value,finance:$('finance-product')?.value};
        const selectedData=()=>JSON.stringify({
          offer:offers().find(x=>x.id===selected.offer),
          lot:(sources.lots||[]).find(x=>x.id===selected.lot),
          stamp:sources.suppliers?.[$('source').value]?.updated
        });
        const previousData=selectedData(), previousPreview=last, previousText=$('preview').textContent;
        sources=result.sources; sourceStatus();
        options($('lot'),sources.lots.map(x=>({id:x.id,name:x.name})), 'Без привязки');
        filter(); bindingOptions();
        $('lot').value=selected.lot; $('offer').value=selected.offer; choose(); resetLot();
        if(background && previousPreview && previousData===selectedData() && $('offer').value===selected.offer){
          last=previousPreview; $('preview').textContent=previousText; $('save').disabled=false;
        }
        $('binding-product').value=selected.product; $('binding-lot').value=selected.listing;
        bindingControls();
        if(background && previousRevision && previousBinding===bindingSnapshot()){
          bindingRevision=previousRevision; $('binding-status').textContent=previousBindingText;
          $('binding-save').disabled=false;
        }
        if($('finance-product')){
          options($('finance-product'),(sources.local||[]).map(p=>({id:p.id,name:p.name+' · '+p.id})),
            'Выберите локальный товар');
          $('finance-product').value=selected.finance||'';
        }
      } else {
        sourceStatus();
      }
      if(!background || queueSignature!==JSON.stringify(result.queue)) queue(result.queue);
      if(!background || actionsSignature!==JSON.stringify(result.actions||[])) actions(result.actions||[]);
      const o=$('overview'); o.replaceChildren();
      const add=(title,value,link)=>{const c=make('div','');c.className='studio-tile';c.append(make('h3',title),make('p',value));
        if(link){const a=make('a','Открыть');a.href='#'+link;c.append(a);}o.append(c);};
      add('Каталог','Товаров: '+sources.local.length,'раздел-каталог');
      for(const [name,q] of Object.entries(result.operations.queues)) add('Очередь '+name,
        'Готовы '+q['готово']+' · проверка '+q['ручная_проверка']+' · завершены '+q['завершено'],'раздел-заказы');
      if(result.summary?.stock) add('Локальный склад','Доступно '+result.summary.stock.available+' · в резерве '+result.summary.stock.reserved,'раздел-склад');
      if(result.summary?.orders) add('Заказы ядра','Всего '+result.summary.orders['всего']+' · в работе '+result.summary.orders['в_работе']+' · проверка '+result.summary.orders['ручная_проверка'],'раздел-заказы');
      const links={steam:'раздел-steam',stock:'раздел-склад',suppliers:'раздел-поставщики'};
      for(const s of result.connections.services) add(s.title,s.state,links[s.id]||'подключение-магазина');
      add('Сверка',result.operations.running?'Запущена':'Остановлена','подключение-магазина');
      const f=result.summary?.finance;
      add('Продажи и прибыль',f?.['статус']==='готово' ? 'Заказов '+f['заказов']+' · выручка '+f['выручка']+' '+f['валюта']+' · прибыль '+f['прибыль']+' '+f['валюта'] :
        f?.['статус']==='нужна_проверка' ? 'Проверьте финансовые записи.' : 'Подтверждённых финансовых записей нет.','раздел-финансы');
      add('Балансы площадок','Баланс не подтверждён. Проверьте подключение площадки.','подключение-магазина');
      hasSnapshot=true;
    } catch(e){if(request!==refreshRequest) return;
      snapshotStatus('Снимок не обновлён. Показанные данные могут быть устаревшими. Обновите снимок. '+e.message,'error');
      invalidate();
      if(background) { $('source-status').textContent='Локальный снимок не обновлён. '+e.message; return; }
      $('preview').textContent=e.message; if(!hasSnapshot) $('overview').replaceChildren(make('p',e.message));}
    finally{if(request===refreshRequest) refreshing=false;}
  }
  $('refresh').onclick=()=>void refresh(); $('source').onchange=()=>{$('read-confirm').checked=false; $('offer').value=''; sourceStatus(); filter();};
  $('read-confirm').onchange=sourceStatus;
  $('read').onclick=async()=>{
    const source=$('source').value, currency=$('currency').value;
    if(readPending||sources.isolated||!supplierStates[source]?.configured||!$('read-confirm').checked) return;
    readPending=true; sourceStatus(); $('source-status').textContent='Читаем каталог…';
    try {await api('supplier_read',{source,currency,confirm:true}); await refresh();}
    catch(e){await refresh(); if($('source').value===source) $('source-status').textContent=e.message;}
    finally{readPending=false; $('read-confirm').checked=false; $('read').disabled=true;}
  };
  $('search').oninput=filter; $('sort').onchange=filter; $('stock-filter').onchange=filter;
  $('more').onclick=()=>{limit+=30; table();}; $('offer').onchange=()=>choose(true);
  $('binding-platform').onchange=bindingLots;
  $('binding').addEventListener('input',bindingClear); $('binding').addEventListener('change',bindingClear);
  $('binding').onsubmit=e=>e.preventDefault();
  $('binding-read').onclick=async()=>{bindingClear(); const request=bindingRequest, d=bindingData();
    try {const r=await api('studio_binding_read',{platform:d.platform,product:d.product});
      if(request!==bindingRequest) return;
      if(!d.listing || !Number.isInteger(d.units) || d.units<1 || d.units>100000) throw Error('Укажите лот и количество.');
      if(r['лот_id'] && r['лот_id']!==d.listing) throw Error('У товара уже есть другая привязка.');
      bindingRevision=r['версия']; $('binding-status').textContent=r['название']+' → '+d.platform+' #'+d.listing+' · '+d.units+' ед. Проверено только локально.';
      $('binding-save').disabled=false;
    }catch(e){if(request===bindingRequest) $('binding-status').textContent=e.message;}};
  $('binding-save').onclick=async()=>{if(!bindingRevision || !confirm('Сохранить только локальную привязку?'))return;
    const d=bindingData(); try{await api('studio_binding_save',{...d,revision:bindingRevision,confirm:true});
      bindingClear(); $('binding-status').textContent='Локальная привязка сохранена.';
    }catch(e){bindingClear(); $('binding-status').textContent=e.message;}};
  $('form').addEventListener('input',invalidate); $('lot').onchange=()=>{invalidate(); resetLot();};
  $('check-lot').onclick=async()=>{
    const lot=(sources.lots||[]).find(x=>x.id===$('lot').value); if(!lot||sources.isolated) return;
    const request=++lotRequest; $('check-lot').disabled=true; $('lot-status').textContent='Читаем лот…';
    try {const row=await api('market_read',{operation:lot.platform==='FunPay'?'funpay_listing':'playerok_listing',identity:String(lot.listing)});
      if(request!==lotRequest) return;
      $('lot-status').textContent='Ответ площадки · '+row.name+' · '+(row.price??'Цена не подтверждена')+' '+
        (row.currency??'')+' · остаток '+(row.quantity??'не подтверждён')+(row.status?' · '+row.status:'');
    }catch(e){if(request===lotRequest) $('lot-status').textContent=e.message;}
    finally{if(request===lotRequest) $('check-lot').disabled=false;}
  };
  $('form').onsubmit=async e=>{e.preventDefault(); invalidate(); const request=previewRequest, input=data();
    try{const p=await api('studio_preview',{draft:input});
      if(request!==previewRequest) return;
      last=input;
      $('preview').textContent='Прибыль за количество '+p.figures.profit+' '+p.offer.currency+' · маржа '+p.figures.margin+
      '% · минимальная цена за единицу '+p.figures.minimum+' · закупка за количество '+p.figures.total+
        ' '+p.offer.currency+' · цена продажи в '+p.offer.currency+' без конвертации'+
        (p.warnings.length?' · '+p.warnings.join(' ')+' Подготовка изменения недоступна до устранения предупреждений.':'');
      $('save').disabled=false;
    }catch(err){if(request===previewRequest) $('preview').textContent=err.message;}};
  $('save').onclick=async()=>{if(!last||!confirm('Сохранить локальное предложение?'))return;
    try{queue(await api('studio_save',{draft:last,confirm:true})); invalidate();}
    catch(e){$('preview').textContent=e.message;}};
  document.addEventListener('seller-data-changed',()=>void refresh());
  document.querySelector('#обновить-снимок')?.addEventListener('click',()=>void refresh());
  window.addEventListener('hashchange',()=>{
    let hash; try{hash=decodeURIComponent(location.hash);}catch{return;}
    if(['#рабочий-стол','#студия-лотов'].includes(hash)) void refresh();
  });
  // Читается только локальный снимок. Внешний каталог обновляется отдельно по согласию.
  setInterval(()=>{
    const studio=document.querySelector('[data-page="студия-лотов"]');
    const overview=document.querySelector('[data-page="рабочий-стол"]');
    if(((studio && !studio.hidden)||(overview && !overview.hidden)) && !document.hidden && document.querySelector('#токен')?.value.trim())
      void refresh(true);
  },30000);
  let attempts=0; const start=()=>{if(document.querySelector('#токен')?.value.trim()) void refresh();
    else if(++attempts<100) setTimeout(start,200);}; start();
})();
"""
