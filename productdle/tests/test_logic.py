import datetime

import random

from django.test import SimpleTestCase

from productdle import logic

from .factories import make_product


class DailyTargetTest(SimpleTestCase):
    def setUp(self):
        logic._target_cache.clear()
        self.products = [
            make_product(id=1, name="Cola", price=2500, caffeine_mg=34, categories=["Sodavand"], rooms=["Kælder"]),
            make_product(id=2, name="Mørk øl", price=3000, alcohol_ml=7.5, categories=["Øl"]),
        ]

    def tearDown(self):
        logic._target_cache.clear()

    def test_pick_is_deterministic_per_day(self):
        day = datetime.date(2026, 11, 11)
        rng1 = random.Random(f"{logic.SEED_PREFIX}-{day.isoformat()}")
        rng2 = random.Random(f"{logic.SEED_PREFIX}-{day.isoformat()}")
        self.assertEqual(rng1.choice(self.products).id, rng2.choice(self.products).id)

    def test_daily_target_is_same_for_the_day(self):
        first = logic.daily_target(self.products)
        second = logic.daily_target(self.products)
        self.assertIsNotNone(first)
        self.assertEqual(first.id, second.id)

    def test_empty_pool_has_no_target(self):
        self.assertIsNone(logic.daily_target([]))

    def test_target_survives_a_reordered_pool(self):
        first = logic.daily_target(self.products)
        reordered = list(reversed(self.products))
        self.assertEqual(logic.daily_target(reordered).id, first.id)

    def test_target_does_not_depend_on_the_pool_order(self):
        first = logic.daily_target(self.products, datetime.date(2026, 11, 11))
        logic._target_cache.clear()
        reordered = list(reversed(self.products))
        self.assertEqual(logic.daily_target(reordered, datetime.date(2026, 11, 11)).id, first.id)

    def test_cached_target_survives_the_pool_changing(self):
        day = datetime.date(2026, 11, 11)
        first = logic.daily_target(self.products, day)
        aged = [
            make_product(id=1, name="Cola", last_sale_days=None),
            make_product(id=2, name="Mørk øl", last_sale_days=0),
        ]
        self.assertEqual(logic.daily_target(aged, day).id, first.id)

    def test_pool_is_the_wares_sold_within_three_years(self):
        products = [
            make_product(id=1, name="Cola", last_sale_days=0),
            make_product(id=2, name="Fanta", last_sale_days=3 * 365),
            make_product(id=3, name="Gammel", last_sale_days=3 * 365 + 1),
            make_product(id=4, name="Aldrig", last_sale_days=None),
        ]
        self.assertEqual([p.id for p in logic.answer_pool(products)], [1, 2])

    def test_target_is_never_an_unsold_ware(self):
        products = [
            make_product(id=1, name="Cola", last_sale_days=0),
            make_product(id=2, name="Gammel", last_sale_days=3 * 365 + 1),
            make_product(id=3, name="Aldrig", last_sale_days=None),
        ]
        start = datetime.date(2026, 1, 1)
        for offset in range(400):
            logic._target_cache.clear()
            target = logic.daily_target(products, start + datetime.timedelta(days=offset))
            self.assertEqual(target.id, 1)

    def test_no_answer_when_nothing_was_sold_recently(self):
        products = [
            make_product(id=2, name="Gammel", last_sale_days=3 * 365 + 1),
            make_product(id=3, name="Aldrig", last_sale_days=None),
        ]
        self.assertEqual(logic.answer_pool(products), [])
        self.assertIsNone(logic.daily_target(products, datetime.date(2026, 1, 1)))


class CompareTest(SimpleTestCase):
    def setUp(self):
        self.cola = make_product(
            id=1,
            name="Cola",
            price=2500,
            caffeine_mg=34,
            categories=["Sodavand"],
            rooms=["Kælder"],
            sales_window=3,
            total_sales=2,
        )
        self.beer = make_product(
            id=2, name="Mørk øl", price=3000, alcohol_ml=7.5, categories=["Øl"], sales_window=600, total_sales=500
        )

    def test_compare_exact_product_all_correct(self):
        columns = logic.compare(self.cola, self.cola)
        self.assertTrue(all(c["status"] == "correct" for c in columns))

    def test_compare_columns_for_guess_vs_target(self):
        # Cola vs beer: cheaper, different category, no alcohol, different
        # room, and far fewer sales.
        by_key = {c["key"]: c for c in logic.compare(self.cola, self.beer)}
        self.assertEqual(by_key["id"]["status"], "wrong")
        self.assertEqual(by_key["price"]["status"], "low")
        self.assertEqual(by_key["category"]["status"], "wrong")
        self.assertEqual(by_key["alcohol"]["status"], "low")  # 0 ml < 7.5 ml
        self.assertEqual(by_key["rooms"]["status"], "wrong")
        self.assertEqual(by_key["sales"]["status"], "low")
        self.assertEqual(by_key["total"]["status"], "low")

    def test_id_never_shows_a_direction(self):
        for guess, target in ((self.cola, self.beer), (self.beer, self.cola)):
            by_key = {c["key"]: c for c in logic.compare(guess, target)}
            self.assertEqual(by_key["id"]["status"], "wrong")

    def test_compare_values_are_used_in_cells(self):
        by_key = {c["key"]: c for c in logic.compare(self.cola, self.beer)}
        self.assertEqual(by_key["price"]["value"], "25.00")
        self.assertEqual(by_key["alcohol"]["value"], "0.0 ml")
        self.assertEqual(by_key["rooms"]["value"], "Kælder")

    def test_shared_category_is_partial_not_correct(self):
        # Same single category is a full match; sharing one of several is not.
        same = make_product(id=3, name="Fanta", categories=["Sodavand"])
        by_key = {c["key"]: c for c in logic.compare(self.cola, same)}
        self.assertEqual(by_key["category"]["status"], "correct")

        wider = make_product(id=4, name="Cola & Fanta", categories=["Sodavand", "Øl"])
        by_key = {c["key"]: c for c in logic.compare(self.cola, wider)}
        self.assertEqual(by_key["category"]["status"], "partial")

    def test_rooms_follow_the_same_rule(self):
        two_rooms = make_product(id=5, name="Begge", rooms=["Kælder", "Stuen"])
        by_key = {c["key"]: c for c in logic.compare(self.cola, two_rooms)}
        self.assertEqual(by_key["rooms"]["status"], "partial")

        same_room = make_product(id=6, name="Kælder", rooms=["Kælder"])
        by_key = {c["key"]: c for c in logic.compare(self.cola, same_room)}
        self.assertEqual(by_key["rooms"]["status"], "correct")

        other_room = make_product(id=7, name="Stuen", rooms=["Stuen"])
        by_key = {c["key"]: c for c in logic.compare(self.cola, other_room)}
        self.assertEqual(by_key["rooms"]["status"], "wrong")

    def test_empty_sets_match_each_other(self):
        bare = make_product(id=8, name="Gaffel", categories=(), rooms=())
        by_key = {c["key"]: c for c in logic.compare(bare, bare)}
        self.assertEqual(by_key["category"]["status"], "correct")
        self.assertEqual(by_key["rooms"]["status"], "correct")

    def test_sales_are_shown_as_ranges(self):
        empty = make_product(id=4, name="Udsolgt", sales_window=0)
        rare = make_product(id=5, name="Sjælden", sales_window=3)  # 1/month
        by_key = {c["key"]: c for c in logic.compare(rare, empty)}
        self.assertEqual(by_key["sales"]["status"], "correct")
        self.assertEqual(by_key["sales"]["value"], "0-50")

    def test_sales_direction_follows_the_real_counts(self):
        below = make_product(id=4, name="Lige under", sales_window=297)  # 99/month
        above = make_product(id=5, name="Lige over", sales_window=300)  # 100/month
        by_key = {c["key"]: c for c in logic.compare(below, above)}
        self.assertEqual(by_key["sales"]["status"], "low")
        self.assertEqual(by_key["sales"]["value"], "50-100")
        self.assertEqual(by_key["total"]["status"], "correct")

        by_key = {c["key"]: c for c in logic.compare(above, below)}
        self.assertEqual(by_key["sales"]["status"], "high")
        self.assertEqual(by_key["sales"]["value"], "100-1000")

    def test_total_sales_are_shown_as_ranges(self):
        small = make_product(id=4, name="Lille", total_sales=99)
        large = make_product(id=5, name="Stor", total_sales=100)
        by_key = {c["key"]: c for c in logic.compare(small, large)}
        self.assertEqual(by_key["total"]["status"], "low")
        self.assertEqual(by_key["total"]["value"], "50-100")

        by_key = {c["key"]: c for c in logic.compare(large, small)}
        self.assertEqual(by_key["total"]["status"], "high")
        self.assertEqual(by_key["total"]["value"], "100-1000")

    def test_gap_str_boundaries(self):
        self.assertEqual(logic.gap_str(0), "0-50")
        self.assertEqual(logic.gap_str(49.9), "0-50")
        self.assertEqual(logic.gap_str(50), "50-100")
        self.assertEqual(logic.gap_str(99.9), "50-100")
        self.assertEqual(logic.gap_str(100), "100-1000")
        self.assertEqual(logic.gap_str(999), "100-1000")
        self.assertEqual(logic.gap_str(1000), "1000-10000")
        self.assertEqual(logic.gap_str(154000), "100000+")

    def test_numbers_are_compared_without_a_tolerance(self):
        cases = [
            ("price", {"price": 2499}, {"price": 2500}),
            ("alcohol", {"alcohol_ml": 7.4}, {"alcohol_ml": 7.5}),
            ("last_sale", {"last_sale_days": 9}, {"last_sale_days": 10}),
        ]
        for key, low, high in cases:
            lower = make_product(name="Lavere", **low)
            higher = make_product(name="Højere", **high)
            self.assertEqual({c["key"]: c for c in logic.compare(lower, higher)}[key]["status"], "low", key)
            self.assertEqual({c["key"]: c for c in logic.compare(higher, lower)}[key]["status"], "high", key)

    def test_only_the_ranges_ignore_the_exact_numbers(self):
        few = make_product(id=6, name="Få", sales_window=3, total_sales=7)
        many = make_product(id=7, name="Mange", sales_window=60, total_sales=40)
        by_key = {c["key"]: c for c in logic.compare(few, many)}
        self.assertEqual(by_key["sales"]["status"], "correct")
        self.assertEqual(by_key["total"]["status"], "correct")

    def test_empty_category_and_rooms_render_as_dash(self):
        bare = make_product(id=5, name="Gaffel", categories=(), rooms=())
        stats = logic.product_stats(bare)
        self.assertEqual(stats["category"], "-")
        self.assertEqual(stats["rooms"], "-")


class LayoutTest(SimpleTestCase):
    def test_columns(self):
        keys = [c["key"] for c in logic.COLUMNS]
        self.assertNotIn("caffeine", keys)
        self.assertIn("last_sale", keys)
        self.assertIn("named", keys)
        self.assertEqual(keys[:2], ["id", "price"])


class NamedAndLastSaleTest(SimpleTestCase):
    def test_named_column_is_a_boolean_match(self):
        yes = make_product(id=1, name="Cola", alias="cola")
        also_yes = make_product(id=2, name="Fanta", alias="fanta")
        no = make_product(id=3, name="Vand")
        by_key = {c["key"]: c for c in logic.compare(yes, also_yes)}
        self.assertEqual(by_key["named"]["status"], "correct")
        self.assertEqual(by_key["named"]["value"], "Ja")

        by_key = {c["key"]: c for c in logic.compare(yes, no)}
        self.assertEqual(by_key["named"]["status"], "wrong")
        self.assertEqual(by_key["named"]["value"], "Ja")
        self.assertEqual(logic.named_str(no), "Nej")

    def test_last_sale_is_directional(self):
        recent = make_product(id=1, name="Cola", last_sale_days=3)
        old = make_product(id=2, name="Fanta", last_sale_days=40)

        by_key = {c["key"]: c for c in logic.compare(recent, old)}
        self.assertEqual(by_key["last_sale"]["status"], "low")
        self.assertEqual(by_key["last_sale"]["value"], "3 dage")

        by_key = {c["key"]: c for c in logic.compare(old, recent)}
        self.assertEqual(by_key["last_sale"]["status"], "high")

    def test_never_sold_products(self):
        never = make_product(id=1, name="Ny vare", last_sale_days=None)
        sold = make_product(id=2, name="Cola", last_sale_days=5)

        by_key = {c["key"]: c for c in logic.compare(never, never)}
        self.assertEqual(by_key["last_sale"]["status"], "correct")
        self.assertEqual(by_key["last_sale"]["value"], "aldrig")

        by_key = {c["key"]: c for c in logic.compare(never, sold)}
        self.assertEqual(by_key["last_sale"]["status"], "wrong")

    def test_last_sale_wording(self):
        self.assertEqual(logic.last_sale_str(None), "aldrig")
        self.assertEqual(logic.last_sale_str(0), "i dag")
        self.assertEqual(logic.last_sale_str(1), "1 dag")
        self.assertEqual(logic.last_sale_str(12), "12 dage")

    def test_first_sale_is_shown_as_month_and_year(self):
        product = make_product(id=6, name="Ny", first_sale=datetime.date(2024, 3, 9))
        by_key = {c["key"]: c for c in logic.compare(product, product)}
        self.assertEqual(by_key["first_sale"]["value"], "marts 2024")
        self.assertEqual(by_key["first_sale"]["status"], "correct")

    def test_first_sale_is_green_within_the_same_month(self):
        early = make_product(id=6, name="Tidlig", first_sale=datetime.date(2024, 3, 2))
        late = make_product(id=7, name="Sen", first_sale=datetime.date(2024, 3, 28))
        by_key = {c["key"]: c for c in logic.compare(early, late)}
        self.assertEqual(by_key["first_sale"]["status"], "correct")

    def test_first_sale_direction_follows_the_dates(self):
        older = make_product(id=6, name="Ældre", first_sale=datetime.date(2023, 12, 20))
        newer = make_product(id=7, name="Nyere", first_sale=datetime.date(2024, 1, 3))

        by_key = {c["key"]: c for c in logic.compare(older, newer)}
        self.assertEqual(by_key["first_sale"]["status"], "low")
        self.assertEqual(by_key["first_sale"]["value"], "december 2023")

        by_key = {c["key"]: c for c in logic.compare(newer, older)}
        self.assertEqual(by_key["first_sale"]["status"], "high")
        self.assertEqual(by_key["first_sale"]["value"], "januar 2024")

    def test_first_sale_without_a_sale(self):
        never = make_product(id=6, name="Aldrig")
        sold = make_product(id=7, name="Solgt", first_sale=datetime.date(2020, 1, 1))
        by_key = {c["key"]: c for c in logic.compare(never, never)}
        self.assertEqual(by_key["first_sale"]["value"], "aldrig")
        self.assertEqual(by_key["first_sale"]["status"], "correct")

        by_key = {c["key"]: c for c in logic.compare(never, sold)}
        self.assertEqual(by_key["first_sale"]["status"], "wrong")


class ProductStatsTest(SimpleTestCase):
    def test_product_stats_shape(self):
        product = make_product(
            id=1,
            name="Cola",
            price=2500,
            caffeine_mg=34,
            categories=["Sodavand"],
            rooms=["Kælder"],
            alias="cola",
            sales_window=3,
            total_sales=2,
            last_sale_days=4,
            first_sale=datetime.date(2024, 3, 9),
        )
        self.assertEqual(
            logic.product_stats(product),
            {
                "id": "1",
                "name": "Cola",
                "alias": "cola",
                "image": "",
                "price": "25.00",
                "category": "Sodavand",
                "alcohol": "0.0 ml",
                "rooms": "Kælder",
                "sales": "0-50",
                "total": "0-50",
                "first_sale": "marts 2024",
                "last_sale": "4 dage",
                "named": "Ja",
            },
        )

    def test_clean_name_strips_markup(self):
        self.assertEqual(logic.clean_name("Cocio <b>(Mellem)</b>"), "Cocio (Mellem)")


class CatalogTest(SimpleTestCase):
    def setUp(self):
        self.products = [
            make_product(id=1, name="Cola", categories=["Sodavand"], rooms=["Kælder"]),
            make_product(id=2, name="Pepsi", categories=["Sodavand", "Vand"], rooms=["Kælder", "Stuen"]),
        ]

    def test_rows_carry_their_rooms_and_categories(self):
        rows = logic.catalog_rows(self.products)
        self.assertEqual(rows[0]["categories"], ["Sodavand"])
        self.assertEqual(rows[1]["rooms"], ["Kælder", "Stuen"])

    def test_facets_count_products_per_room_and_category(self):
        facets = logic.catalog_facets(self.products)
        self.assertEqual(facets["rooms"], [{"name": "Kælder", "count": 2}, {"name": "Stuen", "count": 1}])
        self.assertEqual(facets["categories"], [{"name": "Sodavand", "count": 2}, {"name": "Vand", "count": 1}])


class SearchTest(SimpleTestCase):
    def setUp(self):
        self.products = [
            make_product(id=7, name="ChokoMælk", price=1500, alias="choko"),
            make_product(id=8, name="Cola", price=2500),
        ]

    def test_search_matches_danish_case_insensitive(self):
        ids = [p.id for p in logic.search_products(self.products, "CHOKOMÆLK", 10)]
        self.assertIn(7, ids)

    def test_search_matches_alias_case_insensitive(self):
        ids = [p.id for p in logic.search_products(self.products, "CHOKO", 10)]
        self.assertIn(7, ids)

    def test_search_matches_id(self):
        ids = [p.id for p in logic.search_products(self.products, "8", 10)]
        self.assertEqual(ids, [8])

    def test_search_ignores_markup_in_names_and_aliases(self):
        products = [make_product(id=9, name="Cocio <b>(Mellem)</b>", alias="cocio <i>m</i>")]
        self.assertEqual([p.id for p in logic.search_products(products, "cocio (mellem)", 10)], [9])
        self.assertEqual([p.id for p in logic.search_products(products, "cocio m", 10)], [9])

    def test_empty_query_matches_nothing(self):
        self.assertEqual(logic.search_products(self.products, "  ", 10), [])

    def test_limit_is_respected(self):
        self.assertEqual(len(logic.search_products(self.products, "o", 1)), 1)
