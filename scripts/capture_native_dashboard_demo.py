"""Снимок только синтетической панели из WebView2 без захвата рабочего стола."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import struct
import tempfile
import threading
import time

_SIZES = {'full-hd': (1920, 1080), 'qhd': (2560, 1440)}
_PAGES = {
    'home': 'главная',
    'orders': 'раздел-заказы',
    'funpay': 'раздел-funpay',
    'playerok': 'раздел-playerok',
    'steam': 'раздел-steam',
    'catalog': 'раздел-каталог',
    'system': 'раздел-система',
}
_PNG = b'\x89PNG\r\n\x1a\n'
_ZOOM = 0.6
_ZOOMS = (0.6, 1.0)


def png_size(data: bytes) -> tuple[int, int]:
    if len(data) < 24 or data[:8] != _PNG or data[12:16] != b'IHDR':
        raise ValueError('WebView2 не вернул PNG.')
    return struct.unpack('>II', data[16:24])


def _webview(control):
    if control.GetType().FullName == 'Microsoft.Web.WebView2.WinForms.WebView2':
        return control
    for child in control.Controls:
        result = _webview(child)
        if result is not None:
            return result
    return None


def _capture(window) -> bytes:
    # WebView2 требует вызова на потоке окна Windows Forms.
    from System import Func, Object, TimeSpan
    from System.IO import MemoryStream
    from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat

    form = window.native
    stream = MemoryStream()

    def begin():
        view = _webview(form)
        if view is None or view.CoreWebView2 is None:
            raise RuntimeError('WebView2 ещё не готов.')
        return view.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png, stream)

    try:
        task = form.Invoke(Func[Object](begin))
        if not task.Wait(TimeSpan.FromSeconds(15)):
            raise TimeoutError('Истекло время захвата WebView2.')
        task.GetAwaiter().GetResult()
        return bytes(stream.ToArray())
    finally:
        stream.Dispose()


def _resize_viewport(window, width: int, height: int, zoom: float) -> None:
    from System import Action
    from System.Drawing import Size

    form = window.native

    # Масштаб применяется только к изолированному демопрофилю WebView2.
    def apply_zoom():
        view = _webview(form)
        if view is None:
            raise RuntimeError('WebView2 ещё не готов.')
        view.ZoomFactor = zoom

    old_ratio = float(window.evaluate_js('window.devicePixelRatio'))
    form.Invoke(Action(apply_zoom))
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        ratio = float(window.evaluate_js('window.devicePixelRatio'))
        if abs(ratio - old_ratio * zoom) < .02:
            break
        time.sleep(.1)
    else:
        raise TimeoutError('Масштаб WebView2 не применился.')
    if not 0.5 <= ratio <= 5:
        raise ValueError('Некорректный масштаб WebView2.')

    def resize():
        size = Size(round(width * ratio), round(height * ratio))
        if zoom == 1.0:
            # Windows ограничивает размер формы экраном. Размер самого WebView2
            # можно задать независимо, а CapturePreview читает его поверхность.
            from System.Windows.Forms import DockStyle
            view = _webview(form)
            view.Dock = getattr(DockStyle, 'None')
            view.Size = size
        else:
            form.ClientSize = size

    form.Invoke(Action(resize))


@contextmanager
def _isolated_profile(profile_root: Path):
    previous = os.environ.get('LOCALAPPDATA')
    with tempfile.TemporaryDirectory(prefix='native-demo-', dir=profile_root, ignore_cleanup_errors=True) as profile:
        os.environ['LOCALAPPDATA'] = profile
        try:
            yield profile
        finally:
            if previous is None:
                os.environ.pop('LOCALAPPDATA', None)
            else:
                os.environ['LOCALAPPDATA'] = previous


def _open_page(window, page: str) -> None:
    """Перейти по ссылке навигации и дождаться двух кадров WebView2."""
    name = _PAGES[page]
    target = 'сводка' if page == 'home' else name
    script = """(() => {
      const target = %s;
      const link = Array.from(document.querySelectorAll('nav a[href^="#"]'))
        .find(item => item.getAttribute('href') === '#' + target);
      if (!link) return false;
      window.__nativeCapturePainted = false;
      link.click();
      requestAnimationFrame(() => requestAnimationFrame(() => {
        window.__nativeCapturePainted = true;
      }));
      return true;
    })()""" % json.dumps(target)
    if not window.evaluate_js(script):
        raise RuntimeError('Ссылка раздела не найдена.')
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        ready = window.evaluate_js("""(() => {
          const page = Array.from(document.querySelectorAll('.страница'))
            .find(item => item.dataset.page === %s);
          const dataReady = %s !== 'orders' || Boolean(document.querySelector('#строки-заказов tr'));
          return Boolean(page && !page.hidden && window.__nativeCapturePainted && dataReady);
        })()""" % (json.dumps(name), json.dumps(page)))
        if ready:
            return
        time.sleep(.1)
    raise TimeoutError('Раздел панели не отобразился.')


def _capture_demo(size: str, outputs: dict[str, Path], profile_root: Path, zoom: float) -> dict:
    """Открыть только демосервер и сохранить PNG в новый файл."""
    width, height = _SIZES[size]
    if zoom not in _ZOOMS:
        raise ValueError('Масштаб WebView2 должен быть 0.6 или 1.0.')
    outputs = {page: Path(path).resolve() for page, path in outputs.items()}
    profile_root = Path(profile_root).resolve(strict=True)
    if not outputs or any(page not in _PAGES for page in outputs):
        raise ValueError('Укажите поддерживаемые разделы панели.')
    if len(set(outputs.values())) != len(outputs) or any(
        not output.parent.is_dir() or output.exists() or output.suffix.lower() != '.png'
        for output in outputs.values()
    ):
        raise ValueError('Укажите новый PNG в существующей папке.')
    import webview
    from dashboard_demo import создать_демо_сервер

    with _isolated_profile(profile_root) as profile, создать_демо_сервер(порт=0) as server:
        stop, loaded = threading.Event(), threading.Event()
        result, errors = {}, []
        server.timeout = 0.25
        window = webview.create_window('Steam Cart Manager — проверка демо',
                                       f'http://127.0.0.1:{server.server_port}/',
                                       width=width, height=height, x=0, y=0, focus=False)
        window.events.loaded += loaded.set

        def serve():
            while not stop.is_set():
                server.handle_request()

        def take():
            state = {}
            try:
                if not loaded.wait(30):
                    raise TimeoutError('Демо не загрузилось.')
                _resize_viewport(window, width, height, zoom)
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    state = json.loads(window.evaluate_js(
                        "JSON.stringify({width:innerWidth,height:innerHeight,ready:document.querySelector('#состояние-снимка')?.dataset.state === 'ok'})"))
                    if state.get('ready') and abs(state['width'] - width) <= 1 and abs(state['height'] - height) <= 1:
                        break
                    time.sleep(.25)
                else:
                    raise TimeoutError('Не удалось получить заданный размер области WebView2.')
                viewport = json.loads(window.evaluate_js('JSON.stringify({width:innerWidth,height:innerHeight})'))
                images = {}
                for page, output in outputs.items():
                    _open_page(window, page)
                    image = _capture(window)
                    pixels = png_size(image)
                    with output.open('xb') as file:
                        file.write(image)
                    images[page] = {'output': str(output), 'png': list(pixels)}
                result.update(requested=[width, height], viewport=viewport, images=images, zoom=zoom)
            except Exception as exc:
                errors.append(f'{type(exc).__name__}: {exc} {state}')
            finally:
                window.destroy()

        worker = threading.Thread(target=serve, daemon=True)
        worker.start()
        try:
            webview.start(func=take, gui='edgechromium', private_mode=True, storage_path=profile)
        finally:
            stop.set()
            worker.join(timeout=3)
        if errors or not result:
            raise RuntimeError('Не удалось получить снимок WebView2: ' + ', '.join(errors))
        return result


def capture_demo(size: str, output: Path, profile_root: Path, *, zoom: float = _ZOOM) -> dict:
    """Сохранить главную панель в новый PNG."""
    result = _capture_demo(size, {'home': output}, profile_root, zoom)
    result['png'] = result['images']['home']['png']
    return result


def capture_pages(size: str, pages: list[str], output_dir: Path, profile_root: Path, *, zoom: float = _ZOOM) -> dict:
    """Сохранить выбранные разделы в отдельные новые PNG."""
    if len(set(pages)) != len(pages):
        raise ValueError('Разделы не должны повторяться.')
    return _capture_demo(size, {page: Path(output_dir) / f'{size}-{page}.png' for page in pages}, profile_root, zoom)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--size', required=True, choices=_SIZES)
    parser.add_argument('--zoom', type=float, choices=_ZOOMS, default=_ZOOM, help='масштаб WebView2, по умолчанию 0.6')
    destination = parser.add_mutually_exclusive_group(required=True)
    destination.add_argument('--output', type=Path, help='новый PNG главной в папке проекта')
    destination.add_argument('--output-dir', type=Path, help='существующая папка для снимков разделов')
    parser.add_argument('--page', action='append', choices=_PAGES, help='раздел для снимка; можно повторять')
    parser.add_argument('--profile-root', required=True, type=Path, help='папка проекта для временного профиля')
    args = parser.parse_args()
    if args.page and not args.output_dir:
        parser.error('--page требует --output-dir')
    result = (capture_pages(args.size, args.page or list(_PAGES), args.output_dir, args.profile_root, zoom=args.zoom)
              if args.output_dir else capture_demo(args.size, args.output, args.profile_root, zoom=args.zoom))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
