"""Проверка файлов зависимостей перед сборкой Windows-панели."""
import importlib
import importlib.util
import sys


def check_dependencies() -> list[str]:
    errors = []
    try:
        importlib.import_module("webview")
    except Exception as exc:
        errors.append(f"Не удалось загрузить pywebview: {type(exc).__name__}.")
        return errors
    for module in ("webview.platforms.edgechromium", "webview.platforms.winforms"):
        try:
            if importlib.util.find_spec(module) is None:
                errors.append(f"Не найден модуль {module}.")
        except Exception as exc:
            errors.append(f"Не удалось проверить {module}: {type(exc).__name__}.")
    return errors


if __name__ == "__main__":
    problems = check_dependencies()
    if problems:
        print("Проверьте окружение сборки pywebview:")
        for problem in problems:
            print(problem)
        sys.exit(1)
    print("Модули pywebview для Windows доступны.")
