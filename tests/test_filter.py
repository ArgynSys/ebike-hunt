import unittest

from filter import evaluate_listing, parse_ah, parse_wh


class FilterTests(unittest.TestCase):
    def test_parse_ah_formats(self):
        for value in ["50ah", "50 ah", "50ач", "50 а·ч", "50Ач", "50,5 Ah"]:
            self.assertIn(parse_ah(value), (50, 50.5))

    def test_capacity_parser_converts_mah_and_rejects_impossible_values(self):
        self.assertEqual(parse_ah("52000mAh"), 52)
        self.assertEqual(parse_ah("52 000 мАч"), 52)
        self.assertIsNone(parse_ah("640000 Ah"))
        self.assertIsNone(parse_ah("35000 Ah"))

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

    def test_diy_cost_distinguishes_unit_price_from_lot_price(self):
        unit = evaluate_listing({"title": "Ячейки LiFePO4 EVE MB31 314Ah, 4 шт",
            "description": "10500 цена одной ячейки. Комплектом 4 штуки за 42000", "price": 10500})
        lot = evaluate_listing({"title": "Ячейки LiFePO4 CATL 50Ah, 4 шт", "price": 8000})
        self.assertEqual(unit["build_price"], 224000)
        self.assertFalse(unit["shortlist"])
        self.assertEqual(lot["build_price"], 54000)
        self.assertEqual(lot["wh"], 3200)

    def test_query_category_and_unrelated_page_text_do_not_make_a_listing_battery(self):
        noisy = evaluate_listing({"category": "diy_cells", "title": "Светильник светодиодный призма",
            "description": "Аккумулятор LiFePO4 CATL 150Ah 72V 9600Wh", "price": 1147})
        shirt = evaluate_listing({"category": "diy_cells", "title": "Футболка с принтом Лунная призма",
            "description": "Подходит для аккумуляторов 72V 50Ah", "price": 1099})
        self.assertFalse(noisy["shortlist"])
        self.assertFalse(shirt["shortlist"])
        self.assertIn("not_battery_listing", noisy["rejected_reasons"])

    def test_rejects_rentals_vehicles_and_unknown_voltage_batteries(self):
        rental = evaluate_listing({"title": "Аренда электровелосипеда для курьера",
            "description": "72V / 65Ah, аккумулятор", "price": 600})
        vehicle = evaluate_listing({"title": "Rawrr MANTIS S, 2025, 300 км",
            "description": "Электромотоцикл 72V 35Ah", "price": 170000})
        car_battery = evaluate_listing({"title": "Аккумулятор Varta 60Ah", "price": 10900})
        impossible = evaluate_listing({"title": "Аккумулятор высокотоковый 67.2V 640000Ah", "price": 28000})
        self.assertFalse(rental["shortlist"])
        self.assertFalse(vehicle["shortlist"])
        self.assertFalse(car_battery["shortlist"])
        self.assertFalse(impossible["shortlist"])
        self.assertIsNone(impossible["ah"])

    def test_donor_energy_uses_target_voltage_after_rebuild(self):
        donor = evaluate_listing({"title": "Аккумулятор для электровелосипеда 48V 35Ah",
            "description": "Под восстановление, BMS 40A", "price": 5000})
        self.assertEqual(donor["category"], "donor")
        self.assertEqual(donor["wh"], 2520)
        self.assertEqual(donor["effective_price"], 15000)
        self.assertTrue(donor["shortlist"])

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

    def test_slash_and_listed_capacities_use_lower_bound_and_flag_range(self):
        slash = evaluate_listing({"title": "BMAD Литий-ионный аккумулятор 72В 20/30/40/50/70/100 Ач", "price": 25219})
        listed = evaluate_listing({"title": "GTK / Литий-ионный аккумулятор 72 В, 80 Ач, 100 Ач, 70 Ач, 60 Ач", "price": 43685})
        self.assertEqual(slash["ah"], 20)
        self.assertTrue(slash["flags"]["is_range"])
        self.assertFalse(slash["is_imba"])
        self.assertEqual(listed["ah"], 60)
        self.assertTrue(listed["flags"]["is_range"])
        self.assertFalse(listed["is_imba"])

    def test_rejects_standalone_chargers_repairs_and_48v_18650_packs(self):
        wb_charger = evaluate_listing({"title": "Нет бренда / Зарядное устройство для АКБ, 72В 40-45Ач", "price": 2555})
        smart_charger = evaluate_listing({"title": "Умное зарядное 72V 40-45Ah для АКБ", "price": 6933})
        repair = evaluate_listing({"title": "Сборка и ремон аккумуляторов для всего", "description": "72в 80ah", "price": 300})
        pack_48v = evaluate_listing({"title": "Аккумулятор 48В 50Ач Li-ion 18650 + зарядное устройство", "price": 1960})
        for item in (wb_charger, smart_charger, repair, pack_48v):
            self.assertFalse(item["shortlist"], item["title"])

    def test_single_cell_voltages_classify_as_diy_and_ignore_description_box_counts(self):
        cells = evaluate_listing({
            "title": "Ячейки EVE D21 NMC 50,5 Ач 3,65 В новые, Grade A",
            "description": "Новые ячейки в заводских коробках по 20 шт.",
            "price": 3400,
        })
        lot_per_unit = evaluate_listing({
            "title": "Аккумуляторы lifepo4 Highstar 3.2V 50Ah (20 штук)",
            "price": 2000,
        })
        self.assertEqual(cells["category"], "diy_cells")
        self.assertEqual(cells["build_price"], 82000)
        self.assertFalse(cells["shortlist"])
        self.assertEqual(lot_per_unit["category"], "diy_cells")
        self.assertEqual(lot_per_unit["build_price"], 54000)
        self.assertFalse(lot_per_unit["shortlist"])


if __name__ == "__main__":
    unittest.main()
