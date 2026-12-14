import unittest

from ai_export import build_ai_review, redact_text


class AiExportTests(unittest.TestCase):
    def test_redacts_contact_details_and_embedded_links(self):
        text = "Телефон +7 999 123-45-67; 8 967 XXX-XX-XX; mail a@example.org; https://example.org/profile"
        result = redact_text(text)
        self.assertNotIn("+7 999 123-45-67", result)
        self.assertNotIn("8 967 XXX-XX-XX", result)
        self.assertNotIn("a@example.org", result)
        self.assertNotIn("https://example.org/profile", result)
        self.assertIn("[телефон скрыт]", result)
        self.assertIn("[email скрыт]", result)
        self.assertIn("[ссылка скрыта]", result)

    def test_export_whitelists_fields_and_preserves_listing_url(self):
        result = build_ai_review(
            [
                {
                    "id": 7,
                    "source": "avito",
                    "url": "https://avito.ru/item/7",
                    "title": "Аккумулятор 72V 50Ah",
                    "description": "BMS 80A, телефон 8 999 123-45-67",
                    "seller_type": "private",
                    "price": 24000,
                    "wh": 3600,
                    "flags": {
                        "is_range": False,
                        "weak_bms": False,
                        "private_cookie": "must not leak",
                    },
                    "tags": ["CATL"],
                    "seller_name": "Personal Name",
                }
            ],
            filters={"source": "avito", "private_only": True},
            target={"city": "Novosibirsk", "voltage_v": 72, "series": 20},
        )

        listing = result["listings"][0]
        self.assertEqual(result["schema"], "ebike-hunt.ai-review.v1")
        self.assertEqual(result["count"], 1)
        self.assertEqual(listing["url"], "https://avito.ru/item/7")
        self.assertIn("[телефон скрыт]", listing["description"])
        self.assertNotIn("seller_name", listing)
        self.assertNotIn("private_cookie", listing["flags"])
        self.assertEqual(result["filters"]["source"], "avito")
        self.assertIn("нижнюю границу", result["review_instructions"])


if __name__ == "__main__":
    unittest.main()
