"""Явно включаемая локальная сверка FunPay без выдачи и изменений на площадке."""
from __future__ import annotations

import logging
from threading import Event, Lock, Thread

from services.funpay_inbox_consumer import FunPayInboxConsumer
from services.funpay_order_reader import (
    поставщик_проверки_возврата_funpay, поставщик_цифровой_проверки_funpay,
)
from services.marketplace_inbox_worker import MarketplaceInboxWorker


РЕЖИМ_ПРОВЕРЕННОГО_ЛОТА = "reviewed-offer-id"
РЕЖИМ_АТТЕСТАЦИЙ = "reviewed-order-bindings"


class FunPayReconciliationRuntime:
    """Запускает локальное резервирование только при явном выборе проверенного источника.

    Режим требует предварительной проверки смысла offer_id оператором. Само поле
    не гарантировано площадкой. Выдача и изменение лотов сюда не подключены.
    """

    def __init__(self, *, store_factory, data_root, catalog_loader, guard=lambda fn: fn,
                 session_factory=None, logger=None, источник_связи=None):
        self._store_factory = store_factory
        self._data_root = data_root
        self._catalog_loader = catalog_loader
        self._guard = guard
        self._session_factory = session_factory
        self._source = источник_связи
        self._logger = logger or logging.getLogger(__name__)
        self._lock = Lock()
        self._stop = Event()
        self._thread = None
        self._mode = None

    def start(self, mode):
        """Без точного явного режима не открывать базу и не обращаться к сети."""
        if mode not in (РЕЖИМ_ПРОВЕРЕННОГО_ЛОТА, РЕЖИМ_АТТЕСТАЦИЙ):
            return False
        if mode == РЕЖИМ_АТТЕСТАЦИЙ and not callable(self._source):
            return False
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return not self._stop.is_set() and self._mode == mode
            options = ({"источник_связи": self._source} if mode == РЕЖИМ_АТТЕСТАЦИЙ
                       else {"использовать_поле_лота": True})
            if self._session_factory is not None:
                options["session_factory"] = self._session_factory
            consumer = FunPayInboxConsumer(
                self._store_factory(),
                проверить_покупку=поставщик_цифровой_проверки_funpay(self._data_root, **options),
                проверить_возврат=поставщик_проверки_возврата_funpay(self._data_root, **options),
                загрузить_каталог=self._catalog_loader,
            )
            worker = MarketplaceInboxWorker(
                self._guard(consumer.обработать), marketplace="FunPay", logger=self._logger,
                batch_size=1, max_batches_per_cycle=10,
            )
            self._stop.clear()
            thread = Thread(target=worker.run, args=(self._stop,), name="funpay-core-inbox", daemon=True)
            try:
                thread.start()
            except Exception:
                self._stop.set()
                raise
            self._thread = thread
            self._mode = mode
            return True

    def stop(self, timeout=3):
        """Запросить остановку. Пока поток жив, повторный запуск запрещён."""
        with self._lock:
            self._stop.set()
            thread = self._thread
            if thread is not None:
                thread.join(timeout=timeout)
            return thread is None or not thread.is_alive()

    def state(self):
        """Вернуть состояние потока без запуска сверки и обращения к площадке."""
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                return "stopped"
            return "stopping" if self._stop.is_set() else "running"
