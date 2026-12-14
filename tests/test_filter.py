import unittest

from filter import evaluate_listing, parse_ah, parse_wh


class FilterTests(unittest.TestCase):
    def test_parse_ah_formats(self):
        for value in ["50ah", "50 ah", "50ач", "50 а·ч", "50Ач", "50,5 Ah"]:
            self.assertIn(parse_ah(value), (50, 50.5))

    def test_parse_wh(self):
        self.assertEqual(parse_wh("5180 Вт·ч"), 5180)

    def test_description_snippet_contributes_to_configuration(self):
        item = evaluate_listing({"title": "Аккумулятор", "snippet": "72V 50Ah CATL, зарядное 84V 5A", "price": 30000})
        self.assertEqual(item["voltage"], 72)
        self.assertEqual(item["ah"], 50)
        self.assertIn("CATL", item["flags"]["cell_brands"])
        self.assertEqual(item["effective_price"], 30000)

    def test_missing_or_weak_charger_adds_cost(self):
        for title in ["Аккумулятор 72V 50Ah", "72V 50Ah, зарядка 2A"]:
            item = evaluate_listing({"title": title, "price": 30000})
            self.assertEqual(item["effective_price"], 34000)
            self.assertEqual(item["wh"], 3600)

    def test_weak_bms_below_60a_adds_upgrade_cost(self):
        weak = evaluate_listing({"title": "АКБ 72V 50Ah BMS 40A зарядка 84V 10A", "price": 30000})
        adequate = evaluate_listing({"title": "АКБ 72V 50Ah BMS 60A зарядка 84V 10A", "price": 30000})
        self.assertEqual(weak["bms_a"], 40)
        self.assertEqual(weak["effective_price"], 36500)
        self.assertEqual(adequate["effective_price"], 30000)

    def test_excludes_wrong_voltage_and_lead(self):
        for title in ["Аккумулятор 48V 50Ah", "Аккумулятор 60В 50 Ач", "Свинцовый аккумулятор 72V 50Ah"]:
            self.assertFalse(evaluate_listing({"title": title, "price": 10000})["shortlist"])

    def test_capacity_range_uses_minimum_and_never_imba(self):
        item = evaluate_listing({"title": "Батарея 72V 25-120 Ач зарядка 84V 10A", "price": 18000})
        self.assertEqual(item["ah"], 25)
        self.assertEqual(item["wh"], 1800)
        self.assertTrue(item["flags"]["is_range"])
        self.assertFalse(item["is_imba"])
        self.assertNotEqual(item["category"], "diy_cells")

    def test_diy_20s_build_cost_and_limit(self):
        item = evaluate_listing({"category": "diy_cells", "title": "Ячейки CATL призмы 50Ah 20 шт, 3.2V", "price": 20000})
        self.assertEqual(item["build_price"], 34000)
        self.assertEqual(item["effective_price"], 34000)
        self.assertEqual(item["wh"], 3200)
        self.assertEqual(item["rub_per_100wh"], 1062.5)
        self.assertTrue(item["shortlist"])

    def test_aliexpress_customs_duty_and_charger(self):
        item = evaluate_listing({"source": "ali", "title": "АКБ 72V 50Ah зарядка 84V 10A", "price": 30000})
        self.assertEqual(item["flags"]["customs_duty"], 1500)
        self.assertEqual(item["effective_price"], 31500)

    def test_energy_gain_and_net_upgrade_cost(self):
        item = evaluate_listing({"title": "АКБ 72V 50Ah зарядка 84V 10A", "price": 30000})
        self.assertEqual(item["gain_pct"], 50)
        self.assertEqual(item["net_upgrade_cost"], 6000)

    def test_drop_is_calculated_and_promoted(self):
        item = evaluate_listing({"title": "АКБ 72V 50Ah зарядка 84V 10A", "price": 30000}, known_price=36000)
        self.assertEqual(item["drop_pct"], 17)
        self.assertTrue(item["is_imba"])


if __name__ == "__main__":
    unittest.main()
