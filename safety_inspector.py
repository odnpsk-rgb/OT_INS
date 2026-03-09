import argparse
import logging
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path
import requests

from config import Config
from image_analyzer import analyze_construction_safety
from report_generator import generate_violation_report

LOG_FILE = "inspector.log"

logging.basicConfig(
    filename=LOG_FILE,
    level=logging.INFO,
    format="[%(asctime)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


def ts():
    return datetime.now().strftime("%H:%M:%S")


def download_telegram_file(file_id: str) -> str:
    """
    Скачать файл из Telegram Bot API по file_id и вернуть локальный путь.
    Требует Config.TELEGRAM_BOT_TOKEN установленного в окружении.
    """
    token = Config.TELEGRAM_BOT_TOKEN
    if not token:
        raise EnvironmentError("TELEGRAM_BOT_TOKEN не задан в окружении (.env)")

    api_base = f"https://api.telegram.org/bot{token}"
    # 1) getFile
    resp = requests.get(f"{api_base}/getFile", params={"file_id": file_id}, timeout=30)
    if resp.status_code != 200:
        raise RuntimeError(f"Не удалось получить file info from Telegram: {resp.status_code} {resp.text}")
    j = resp.json()
    if not j.get("ok"):
        raise RuntimeError(f"Telegram getFile error: {j}")
    file_path = j["result"]["file_path"]

    # 2) download file
    file_url = f"https://api.telegram.org/file/bot{token}/{file_path}"
    r2 = requests.get(file_url, stream=True, timeout=60)
    if r2.status_code != 200:
        raise RuntimeError(f"Не удалось скачать файл из Telegram: {r2.status_code}")

    uploads_dir = Path("uploads")
    uploads_dir.mkdir(parents=True, exist_ok=True)
    local_name = Path(file_path).name
    local_path = uploads_dir / local_name
    with open(local_path, "wb") as f:
        for chunk in r2.iter_content(8192):
            if chunk:
                f.write(chunk)

    return str(local_path)


def main():
    parser = argparse.ArgumentParser(description="safety-inspector-vcli — анализ нарушений охраны труда на фото")
    parser.add_argument("image", nargs="?", help="Путь к фото (JPG/PNG)")
    parser.add_argument("--telegram-file-id", help="Telegram file_id (скачать и обработать через Bot API)")
    parser.add_argument("--object-name", help="Название строительного объекта", default="Строительный объект")
    args = parser.parse_args()

    image_path = args.image
    telegram_file_id = args.telegram_file_id
    object_name = args.object_name

    if telegram_file_id:
        print(f"[{ts()}] Скачиваю файл из Telegram: {telegram_file_id}")
        logger.info(f"Скачивание файла из Telegram: {telegram_file_id}")
        try:
            image_path = download_telegram_file(telegram_file_id)
        except Exception as e:
            msg = f"Ошибка при скачивании файла из Telegram: {e}"
            print(msg)
            logger.exception(msg)
            sys.exit(1)

    if not image_path:
        print("Не указан путь к изображению или --telegram-file-id.")
        sys.exit(1)

    print(f"[{ts()}] Анализирую изображение: {os.path.basename(image_path)}")
    logger.info(f"Запущен анализ для {image_path}")

    # Validate image
    p = Path(image_path)
    if not p.exists():
        msg = f"Файл не найден: {image_path}"
        print(msg)
        logger.error(msg)
        sys.exit(1)

    if p.suffix.lower() not in (".jpg", ".jpeg", ".png"):
        msg = "Неподдерживаемый формат изображения. Поддерживаем: JPG, JPEG, PNG"
        print(msg)
        logger.error(msg)
        sys.exit(1)

    # Ensure output dir
    output_dir = Config.OUTPUT_DIR
    Path(output_dir).mkdir(parents=True, exist_ok=True)

    try:
        violations = analyze_construction_safety(image_path)
    except Exception as e:
        logger.exception("Ошибка при анализе изображения")
        print(f"[{ts()}] Ошибка при анализе изображения: {e}")
        sys.exit(1)

    n = len(violations)
    print(f"[{ts()}] Обнаружено {n} нарушений охраны труда")
    logger.info(f"Найдено {n} нарушений")

    if n == 0:
        print("Нарушений не обнаружено. Отчёт не будет сгенерирован.")
        logger.info("Нарушений не обнаружено.")
        sys.exit(0)

    print(f"[{ts()}] Генерация отчета...")
    try:
        report_path = generate_violation_report(violations, image_path, output_dir, object_name=object_name)
    except Exception:
        logger.exception("Ошибка при генерации отчёта")
        print(f"[{ts()}] Ошибка при генерации отчёта.")
        sys.exit(1)

    print(f"[{ts()}] Отчет сохранен: {report_path}")
    logger.info(f"Отчет сохранен: {report_path}")
    print("✅ Готово! Предписание сформировано.")


if __name__ == "__main__":
    main()

