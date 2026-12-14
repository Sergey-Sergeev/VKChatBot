import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path

from paths import ERRORS_LOG_PATH

_LOG_LOCK = threading.Lock()


def log_error(
    context: str,
    exc: BaseException | None = None,
    log_path: Path = ERRORS_LOG_PATH,
) -> None:
    """
    Записывает критическую ошибку с датой, контекстом и полным traceback
    в Data/errors.log (независимо от режима /logon и /logoff в консоли).
    """
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if exc is not None:
        tb_text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    else:
        tb_text = traceback.format_exc()
        if tb_text.strip() == "NoneType: None":
            tb_text = ""

    entry = f"[{timestamp}] CRITICAL | {context}\n"
    if tb_text:
        entry += tb_text
    entry += "-" * 60 + "\n"

    with _LOG_LOCK:
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as f:
                f.write(entry)
        except OSError:
            pass


def install_global_excepthook() -> None:
    """Перехватывает необработанные исключения, чтобы причина падения сохранилась в errors.log."""
    orig_excepthook = sys.excepthook

    def _handle_uncaught(exc_type, exc_value, exc_traceback):
        if issubclass(exc_type, KeyboardInterrupt):
            orig_excepthook(exc_type, exc_value, exc_traceback)
            return
        log_error("Необработанное критическое исключение", exc_value)
        orig_excepthook(exc_type, exc_value, exc_traceback)

    sys.excepthook = _handle_uncaught