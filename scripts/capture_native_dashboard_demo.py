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
_PNG = b'\x89PNG\r\n\x1a\n'
_ZOOM = 0.6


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


def _resize_viewport(window, width: int, height: int) -> None:
    from System import Action
    from System.Drawing import Size

    form = window.native

    # Масштаб демопрофиля позволяет разместить область CSS на небольшом экране.
    def zoom():
        view = _webview(form)
        if view is None:
            raise RuntimeError('WebView2 ещё не готов.')
        view.ZoomFactor = _ZOOM

    old_ratio = float(window.evaluate_js('window.devicePixelRatio'))
    form.Invoke(Action(zoom))
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        ratio = float(window.evaluate_js('window.devicePixelRatio'))
        if abs(ratio - old_ratio * _ZOOM) < .02:
            break
        time.sleep(.1)
    else:
        raise TimeoutError('Масштаб WebView2 не применился.')
    if not 0.5 <= ratio <= 5:
        raise ValueError('Некорректный масштаб WebView2.')

    def resize():
        form.ClientSize = Size(round(width * ratio), round(height * ratio))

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


def capture_demo(size: str, output: Path, profile_root: Path) -> dict:
    """Открыть только демосервер и сохранить PNG в новый файл."""
    width, height = _SIZES[size]
    output = Path(output).resolve()
    profile_root = Path(profile_root).resolve(strict=True)
    if not output.parent.is_dir() or output.exists() or output.suffix.lower() != '.png':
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
                _resize_viewport(window, width, height)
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
                image = _capture(window)
                pixels = png_size(image)
                with output.open('xb') as file:
                    file.write(image)
                result.update(requested=[width, height], viewport=viewport, png=list(pixels), zoom=_ZOOM)
            except Exception as exc:
                errors.append(f'{type(exc).__name__} {state}')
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--size', required=True, choices=_SIZES)
    parser.add_argument('--output', required=True, type=Path, help='новый PNG в папке проекта')
    parser.add_argument('--profile-root', required=True, type=Path, help='папка проекта для временного профиля')
    args = parser.parse_args()
    print(json.dumps(capture_demo(args.size, args.output, args.profile_root), ensure_ascii=False))


if __name__ == '__main__':
    main()
