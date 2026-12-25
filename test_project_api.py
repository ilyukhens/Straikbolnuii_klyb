"""Выполняйте из распакованной папки командой python -m unittest -v test_project_api."""
import unittest
from unittest.mock import patch

import requests
import project_api as api


class TestProviders(unittest.TestCase):
    def setUp(self):
        flag = patch.object(api, "MODE", "live")
        flag.start()
        self.addCleanup(flag.stop)
        http = patch("project_api.requests.get")
        self.get = http.start()
        self.addCleanup(http.stop)

    def test_demo(self):
        with patch.object(api, "MODE", "demo"):
            for fn, args, expected in (
                (api.weather, (56.85, 53.2), "0.0 °C"),
                (api.price_usd, ("20",), "22.00 USD"),
                (api.book, ("Python",), "Учебный пример"),
            ):
                result = api.load_extra(fn, *args)
                self.assertTrue(result["demo"])
                self.assertIn(expected, result["text"])
        self.get.assert_not_called()

    def test_offline(self):
        with patch.object(api, "MODE", "offline"):
            self.assertIn("истекло", api.load_extra(api.price_usd, 25)["error"])
        self.get.assert_not_called()

    def test_zero_temperature(self):
        self.get.return_value.json.return_value = {"current": {"temperature_2m": 0}}
        result = api.load_extra(api.weather, 56.85, 53.2)
        self.assertEqual(result["text"], "0 °C")
        self.assertFalse(result["demo"])
        self.assertEqual(self.get.call_args.kwargs["timeout"], 4)
        self.assertEqual(self.get.call_args.kwargs["params"]["latitude"], 56.85)
        self.get.return_value.raise_for_status.assert_called_once()

    def test_price(self):
        self.get.return_value.json.return_value = {"rate": 1.2, "date": "2025-01-15"}
        result = api.load_extra(api.price_usd, "10.10")
        self.assertEqual(result["text"], "≈ 12.12 USD (2025-01-15)")

    def test_book(self):
        self.get.return_value.json.return_value = {"docs": [{"title": "Python"}]}
        result = api.load_extra(api.book, "Python")
        self.assertIn("год неизвестен", result["text"])
        self.assertEqual(self.get.call_args.kwargs["params"]["title"], "Python")

    def test_no_books(self):
        self.get.return_value.json.return_value = {"docs": []}
        self.assertIn("не найдено", api.load_extra(api.book, "ABC")["text"])

    def test_invalid_input(self):
        for fn, args in ((api.weather, (100, 40)), (api.book, ("",)),
                         (api.price_usd, ("NaN",)), (api.price_usd, ("-5",))):
            self.assertTrue(api.load_extra(fn, *args)["error"])
        self.get.assert_not_called()

    def test_null_field(self):
        self.get.return_value.json.return_value = {"current": {"temperature_2m": None}}
        self.assertTrue(api.load_extra(api.weather, 1, 2)["error"])

    def test_missing_field(self):
        self.get.return_value.json.return_value = {}
        self.assertTrue(api.load_extra(api.price_usd, 1)["error"])

    def test_http_error(self):
        self.get.return_value.raise_for_status.side_effect = requests.HTTPError()
        self.assertTrue(api.load_extra(api.weather, 1, 2)["error"])
        self.get.return_value.json.assert_not_called()

    def test_timeout(self):
        self.get.side_effect = requests.Timeout()
        self.assertIn("истекло", api.load_extra(api.book, "ABC")["error"])


if __name__ == "__main__":
    unittest.main()
