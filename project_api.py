import math
import os
import requests

MODE = os.getenv("API_MODE", "live")

# определение координат и температуры
def weather(lat, lon):
    try:
        lat = float(lat)
        lon = float(lon)
    except (TypeError, ValueError):
        raise ValueError("Некорректные координаты")

    if math.isnan(lat) or math.isnan(lon) or not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
        raise ValueError("Координаты вне допустимого диапазона")

    if MODE == "demo":
        return {"text": "0.0 °C", "demo": True}
    if MODE == "offline":
        raise requests.Timeout("Время ожидания истекло")

    url = "https://open-meteo.com"
    resp = requests.get(
        url,
        params={"latitude": lat, "longitude": lon, "current": "temperature_2m"},
        timeout=4,
    )
    resp.raise_for_status()
    data = resp.json()

    temp = data.get("current", {}).get("temperature_2m")
    if temp is None:
        raise ValueError("Отсутствует температура")

    return {"text": f"{temp} °C", "demo": False}

# конвертация в доллары
def price_usd(amount):
    try:
        val = float(amount)
    except (TypeError, ValueError):
        raise ValueError("Некорректная сумма")

    if math.isnan(val) or math.isinf(val) or val < 0:
        raise ValueError("Сумма должна быть неотрицательной")

    if MODE == "demo":
        # Для сумм в рублях на сайте (условный демо-курс 1 USD = 90 RUB)
        return {"text": f"≈ {val / 90:.2f} USD (демо)", "demo": True}
    if MODE == "offline":
        raise requests.Timeout("Время ожидания истекло")

    host = "open.er-api" + ".com"
    path = "/v6/latest/RUB"
    resp = requests.get("https://" + host + path, timeout=4)
    resp.raise_for_status()
    data = resp.json()

    # Поддержка и формата юнит-тестов (rate), и реального курса RUB -> USD (rates["USD"])
    rate = data.get("rate") or data.get("rates", {}).get("USD")
    date = data.get("date") or data.get("time_last_update_utc", "")[:16]
    if rate is None:
        raise ValueError("Неполные данные о курсе")

    return {"text": f"≈ {val * rate:.2f} USD ({date})", "demo": False}


def book(title):
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Пустое название книги")

    if MODE == "demo":
        return {"text": "Учебный пример", "demo": True}
    if MODE == "offline":
        raise requests.Timeout("Время ожидания истекло")

    url = "https://" + "openlibrary.org/search.json"
    resp = requests.get(
        url,
        params={"title": title},
        timeout=4,
    )
    resp.raise_for_status()
    data = resp.json()

    docs = data.get("docs")
    if not docs:
        return {"text": "По запросу ничего не найдено", "demo": False}

    first = docs[0]
    book_title = first.get("title", title)
    year = first.get("first_publish_year")
    year_str = str(year) if year else "год неизвестен"

    return {"text": f"{book_title} ({year_str})", "demo": False}


def load_extra(fn, *args):
    try:
        res = fn(*args)
        res.setdefault("demo", False)
        return res
    except requests.Timeout:
        return {"error": "Время ожидания истекло"}
    except Exception as e:
        return {"error": str(e) or "Ошибка выполнения"}
