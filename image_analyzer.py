import os
import json
import base64
import logging
from pathlib import Path

import openai
from config import Config

logger = logging.getLogger(__name__)


def _extract_json_from_text(text):
    """
    Try to find a JSON array in the model output and parse it.
    """
    text = text.strip()
    # If the model returned pure JSON, parse directly
    try:
        return json.loads(text)
    except Exception:
        pass

    # Try to locate the first '[' and last ']' and parse the substring
    start = text.find("[")
    end = text.rfind("]")
    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except Exception:
            pass

    raise ValueError("Не удалось распарсить JSON из ответа модели.")


def analyze_construction_safety(image_path):
    """
    Анализирует изображение строительного объекта на нарушения охраны труда.

    Args:
        image_path (str): Путь к изображению

    Returns:
        list: Список нарушений в формате:
            [
                {
                    "description": "Описание нарушения",
                    "regulation": "Нормативный документ (ГОСТ, СНиП, ТК РФ и т.д.)",
                    "article": "Конкретная статья/пункт (если есть)"
                },
                ...
            ]
    """
    image_file = Path(image_path)
    if not image_file.exists():
        raise FileNotFoundError(f"Файл не найден: {image_path}")

    suffix = image_file.suffix.lower()
    if suffix not in (".jpg", ".jpeg", ".png"):
        raise ValueError("Неподдерживаемый формат изображения. Поддерживаем: JPG, JPEG, PNG")

    if not Config.OPENAI_API_KEY:
        raise EnvironmentError("OPENAI_API_KEY не задан в окружении")

    openai.api_key = Config.OPENAI_API_KEY

    # Read and (if needed) downscale image to keep token/context usage reasonable.
    # Large base64 images easily exceed model context limits — we downscale images
    # to max dimension to reduce size.
    try:
        from PIL import Image
        from io import BytesIO
    except Exception:
        raise RuntimeError("Pillow не установлен. Установите зависимость: pip install Pillow")

    with Image.open(image_path) as img:
        orig_size = Path(image_path).stat().st_size
        target_max_bytes = 80_000  # target around 80 KB to avoid context limits
        max_dim = 512
        quality = 60
        img_bytes = None

        work = img.copy()
        if suffix in (".jpg", ".jpeg") and work.mode != "RGB":
            work = work.convert("RGB")

        # Adaptive loop: reduce quality first, then dimensions until under target size
        while True:
            tmp = work.copy()
            if max(tmp.size) > max_dim:
                tmp.thumbnail((max_dim, max_dim))
            buf = BytesIO()
            if suffix in (".jpg", ".jpeg"):
                tmp.save(buf, format="JPEG", quality=quality, optimize=True)
                mime = "image/jpeg"
            else:
                tmp.save(buf, format="PNG", optimize=True)
                mime = "image/png"
            img_bytes = buf.getvalue()

            if len(img_bytes) <= target_max_bytes:
                break

            if quality > 30:
                quality = max(30, quality - 10)
            else:
                new_dim = max(128, int(max_dim * 0.7))
                if new_dim == max_dim:
                    break
                max_dim = new_dim

            # safety break
            if max_dim <= 128 and quality <= 30:
                break

    reduced_size = len(img_bytes) if img_bytes is not None else 0
    logger.info("Исходный размер файла: %d байт, после сжатия: %d байт (max_dim=%d, quality=%d)", orig_size, reduced_size, max_dim, quality)

    img_b64 = base64.b64encode(img_bytes).decode("utf-8")

    # Try uploading the compressed image to OpenAI Files API and reference it directly in the Responses API.
    OpenAI = getattr(openai, "OpenAI", None)
    file_id = None
    if OpenAI:
        try:
            from io import BytesIO

            client = OpenAI(api_key=Config.OPENAI_API_KEY)
            bio = BytesIO(img_bytes)
            bio.name = f"photo{suffix}"
            # purpose "user_data" recommended for inputs
            logger.info("Uploading image to OpenAI Files API...")
            file_obj = client.files.create(file=bio, purpose="user_data")
            file_id = getattr(file_obj, "id", None) or (file_obj.get("id") if isinstance(file_obj, dict) else None)
            logger.info("Uploaded file id: %s", file_id)
        except Exception as e:
            logger.debug("OpenAI file upload failed: %s", e)
            file_id = None

    # Compose the analysis prompt (in Russian) - ask model to return strict JSON array
    prompt = f"""
Ты — эксперт по охране труда и промышленной безопасности в строительстве в Российской Федерации.

К запросу приложено изображение (файл входит в запрос). Проанализируй приложенное изображение и выяви ВСЕ нарушения требований охраны труда, промышленной безопасности и охраны окружающей среды согласно российскому законодательству.

Для каждого нарушения укажи:
1. description: КОНКРЕТНОЕ описание нарушения (что именно нарушено, кто нарушает)
2. regulation: НОРМАТИВНЫЙ ДОКУМЕНТ (ГОСТ, СНиП, СП, Трудовой кодекс РФ и т.д.)
3. article: Конкретная СТАТЬЯ/ПУНКТ (если возможно)

Важные документы для анализа: Трудовой кодекс РФ, Приказ Минтруда №336н, СП 12-136-2002, ГОСТ 12.0.004-2015, Правила противопожарного режима.

ТИПОВЫЕ НАРУШЕНИЯ для поиска перечислены: СИЗ, ограждения, инструмент, складирование, знаки, электробезопасность, пожарная безопасность, санитарно-бытовые условия, охрана окружающей среды.

ФОРМАТ ОТВЕТА: строго JSON массив объектов:
[
    {{
        "description": "строка с описанием",
        "regulation": "название документа",
        "article": "конкретная статья/пункт"
    }},
    ...
]

Если нарушений нет - верни пустой массив [].
"""

# If file was uploaded to OpenAI, the file will be attached in the API call (file_id if available).

    # If we successfully uploaded the file to OpenAI, call Responses API with file reference
    if file_id and OpenAI:
        try:
            client = OpenAI(api_key=Config.OPENAI_API_KEY)
            logger.info("Calling Responses API with uploaded file_id...")
            resp = client.responses.create(
                model=Config.MODEL,
                input=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "input_file", "file_id": file_id},
                            {"type": "input_text", "text": prompt},
                        ],
                    }
                ],
                max_output_tokens=Config.MAX_TOKENS,
                temperature=0,
            )
        except Exception as e:
            logger.exception("Ошибка при вызове Responses API с file_id")
            # fall back to the generic caller below
            resp = None

    def _call_openai(prompt_text):
        logger.info("Отправка запроса в OpenAI для анализа изображения.")
        failures = []

        # Prefer the new OpenAI client (v2.x): openai.OpenAI(api_key=...)
        OpenAI = getattr(openai, "OpenAI", None)
        if OpenAI:
            try:
                client = OpenAI(api_key=Config.OPENAI_API_KEY)
            except Exception as e:
                failures.append(f"OpenAI(client) error: {e!r}")
                client = None

            if client:
                # Try chat completions
                try:
                    if hasattr(client, "chat") and hasattr(client.chat, "completions"):
                        return client.chat.completions.create(
                            model=Config.MODEL,
                            messages=[{"role": "user", "content": prompt_text}],
                            max_tokens=Config.MAX_TOKENS,
                            temperature=0,
                        )
                except Exception as e:
                    failures.append(f"client.chat.completions.create error: {e!r}")

                # Try responses API as fallback (use max_output_tokens for newer SDKs)
                try:
                    if hasattr(client, "responses") and hasattr(client.responses, "create"):
                        return client.responses.create(model=Config.MODEL, input=prompt_text, max_output_tokens=Config.MAX_TOKENS, temperature=0)
                except Exception as e:
                    failures.append(f"client.responses.create error: {e!r}")

        # Fallback: legacy module-level ChatCompletion
        try:
            if hasattr(openai, "ChatCompletion") and hasattr(openai.ChatCompletion, "create"):
                return openai.ChatCompletion.create(
                    model=Config.MODEL,
                    messages=[{"role": "user", "content": prompt_text}],
                    max_tokens=Config.MAX_TOKENS,
                    temperature=0,
                )
        except Exception as e:
            failures.append(f"openai.ChatCompletion.create error: {e!r}")

        # Fallback: module-level responses (use max_output_tokens)
        try:
            if hasattr(openai, "responses") and hasattr(openai.responses, "create"):
                return openai.responses.create(model=Config.MODEL, input=prompt_text, max_output_tokens=Config.MAX_TOKENS, temperature=0)
        except Exception as e:
            failures.append(f"openai.responses.create error: {e!r}")

        # No method worked — include collected failure reasons
        raise RuntimeError("Не удалось вызвать OpenAI API с текущей версией SDK. Подробности: " + "; ".join(failures))

    if not ('resp' in locals() and resp is not None):
        try:
            resp = _call_openai(prompt)
        except Exception as e:
            logger.exception("Ошибка при обращении к OpenAI API")
            raise

    # Extract text content from various possible response shapes
    def _extract_content(resp_obj):
        # dict-like access
        try:
            if isinstance(resp_obj, dict):
                # legacy ChatCompletion dict
                return resp_obj["choices"][0]["message"]["content"]
        except Exception:
            pass

        # object-like access (new client)
        try:
            # e.g., resp.choices[0].message.content
            choices = getattr(resp_obj, "choices", None)
            if choices:
                first = choices[0]
                msg = getattr(first, "message", None)
                if msg:
                    content = getattr(msg, "content", None)
                    if content:
                        return content
                # some clients return .message.content directly as attribute
                if hasattr(first, "message") and hasattr(first.message, "content"):
                    return first.message.content
        except Exception:
            pass

        # Responses API shapes
        try:
            # dict-like responses
            if isinstance(resp_obj, dict) and "output" in resp_obj:
                out = resp_obj["output"]
                if isinstance(out, list) and out:
                    first = out[0]
                    if "content" in first and isinstance(first["content"], list) and first["content"]:
                        for c in first["content"]:
                            if c.get("type") == "output_text" and "text" in c:
                                return c["text"]
            # object-like: resp.output[0].content[0].text
            out = getattr(resp_obj, "output", None)
            if out and len(out) > 0:
                c0 = out[0]
                content_list = getattr(c0, "content", None)
                if content_list and len(content_list) > 0:
                    citem = content_list[0]
                    text = getattr(citem, "text", None)
                    if text:
                        return text
        except Exception:
            pass

        # Some SDKs provide a convenience field
        text = getattr(resp_obj, "output_text", None) or resp_obj.get("output_text") if isinstance(resp_obj, dict) else None
        if text:
            return text

        raise ValueError("Непредвиденный формат ответа от OpenAI. Невозможно извлечь текст.")

    content = _extract_content(resp)

    # Save raw model output for debugging (helps when JSON parsing fails)
    try:
        debug_dir = Path(Config.OUTPUT_DIR)
        debug_dir.mkdir(parents=True, exist_ok=True)
        debug_file = debug_dir / "last_model_output.txt"
        with open(debug_file, "w", encoding="utf-8") as f:
            f.write(content)
        logger.info("Сохранил raw output модели в %s", str(debug_file))
        logger.debug("Raw model output (preview): %s", content[:1000])
    except Exception:
        logger.exception("Не удалось сохранить raw output модели для отладки")

    # Parse JSON from the content
    violations = _extract_json_from_text(content)

    # Validate structure
    if not isinstance(violations, list):
        raise ValueError("Ожидался JSON-массив нарушений.")

    validated = []
    for item in violations:
        if not isinstance(item, dict):
            continue
        desc = item.get("description", "").strip()
        reg = item.get("regulation", "").strip()
        art = item.get("article", "").strip()
        if desc:
            validated.append({"description": desc, "regulation": reg, "article": art})

    return validated

