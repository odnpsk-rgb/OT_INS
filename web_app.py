import os
import logging
from datetime import datetime
from pathlib import Path

from flask import Flask, request, redirect, url_for, send_from_directory, render_template_string, flash
from werkzeug.utils import secure_filename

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

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg"}

app = Flask(__name__)
app.config["UPLOAD_FOLDER"] = str(Path(".").resolve() / "uploads")
app.config["OUTPUT_FOLDER"] = str(Path(".").resolve() / Config.OUTPUT_DIR)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB
app.secret_key = os.getenv("FLASK_SECRET_KEY", "unsafe-dev-key")

Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)
Path(app.config["OUTPUT_FOLDER"]).mkdir(parents=True, exist_ok=True)


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


INDEX_HTML = """
<!doctype html>
<title>Safety Inspector - Upload</title>
<h1>Загрузите фото строительного объекта</h1>
{% with messages = get_flashed_messages() %}
  {% if messages %}
    <ul>
    {% for msg in messages %}
      <li>{{msg}}</li>
    {% endfor %}
    </ul>
  {% endif %}
{% endwith %}
<form method=post enctype=multipart/form-data action="{{ url_for('upload') }}">
  <input type=file name=file>
  <input type=text name=object_name placeholder="Название объекта (опционально)">
  <input type=submit value=Загрузить>
</form>
"""


@app.route("/", methods=["GET"])
def index():
    return render_template_string(INDEX_HTML)


@app.route("/upload", methods=["POST"])
def upload():
    if "file" not in request.files:
        flash("Файл не выбран")
        return redirect(url_for("index"))

    file = request.files["file"]
    object_name = request.form.get("object_name") or "Строительный объект"

    if file.filename == "":
        flash("Имя файла пусто")
        return redirect(url_for("index"))

    if not allowed_file(file.filename):
        flash("Неподдерживаемый формат. Поддерживаем: JPG, JPEG, PNG")
        return redirect(url_for("index"))

    filename = secure_filename(f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{file.filename}")
    save_path = Path(app.config["UPLOAD_FOLDER"]) / filename
    file.save(save_path)
    logger.info("Файл загружен через веб: %s", str(save_path))

    try:
        violations = analyze_construction_safety(str(save_path))
    except Exception as e:
        logger.exception("Ошибка анализа изображения")
        flash(f"Ошибка при анализе: {e}")
        return redirect(url_for("index"))

    if not violations:
        flash("Нарушений не обнаружено.")
        return redirect(url_for("index"))

    try:
        report_path = generate_violation_report(violations, str(save_path), app.config["OUTPUT_FOLDER"], object_name=object_name)
    except Exception as e:
        logger.exception("Ошибка генерации отчёта")
        flash(f"Ошибка генерации отчёта: {e}")
        return redirect(url_for("index"))

    # Provide download link
    rel = Path(report_path).resolve().relative_to(Path(".").resolve())
    return f"Отчёт сгенерирован: <a href='/{rel.as_posix()}' download>Скачать</a>"


@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename, as_attachment=True)


@app.route("/reports/<path:filename>")
def report_file(filename):
    return send_from_directory(app.config["OUTPUT_FOLDER"], filename, as_attachment=True)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)

