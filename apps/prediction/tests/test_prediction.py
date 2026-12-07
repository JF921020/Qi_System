from unittest import mock

from django.test import SimpleTestCase
from django.urls import reverse

from apps.prediction import service
from apps.prediction.coil_defaults import FIXED_SETTINGS, MODELS, NOMINAL_INPUTS

URL = "prediction:coil-efficiency"
ACP212 = {"coilX": "31", "coilY": "43", "coilT": "0.5", "rxL": "18"}
PAGE_DEFAULTS = {"coilX": "32", "coilY": "25", "coilT": "0.75", "rxL": "14.7"}


def nominal(model):
    # ACP367 不使用線圈厚度，給任意值皆可
    return {name: (0.6 if value is None else value) for name, value in NOMINAL_INPUTS[model].items()}


class CoilModelServiceTests(SimpleTestCase):
    def test_draft_settings_cover_22_fields_and_match_script_fixed_values(self):
        for model in MODELS:
            with self.subTest(model=model):
                defaults = service.default_inputs(model)
                self.assertFalse(set(service.INPUT_FIELDS) & set(defaults))
                self.assertEqual(defaults.keys(), FIXED_SETTINGS[model].keys())
                for name, value in FIXED_SETTINGS[model].items():
                    self.assertAlmostEqual(defaults[name], value, places=5)
                self.assertEqual(defaults["k_used"], 0.75)
                self.assertEqual(defaults["QTx"], 21.35)
                self.assertEqual(defaults["freq"], 100.0)

    def test_each_model_nominal_inputs_select_that_model(self):
        for model in MODELS:
            with self.subTest(model=model):
                result = service.predict_coil_efficiency(nominal(model))
                self.assertEqual(result["status"], "success")
                self.assertEqual(result["selection"]["coil_model"], model)
                self.assertEqual(result["selection"]["distance"], 0)

    def test_locked_fields_must_match_for_a_model_to_be_a_candidate(self):
        # BHC2504 鎖定 coilT=0.6；厚度改成 0.7 後不能選 BHC2504
        values = {**nominal("BHC2504"), "coilT": 0.7}
        names = [model for _, model, _ in service.rank_models(values)]
        self.assertNotIn("BHC2504", names)
        self.assertIn("ACP212", names)

    def test_acp367_reports_thickness_as_ignored(self):
        result = service.predict_coil_efficiency(nominal("ACP367"))
        self.assertEqual(result["selection"]["ignored_inputs"], ["coilT"])

    def test_parse_inputs_rejects_missing_and_invalid_values(self):
        for bad in ({}, {**ACP212, "rxL": ""}, {**ACP212, "coilT": "abc"},
                    {**ACP212, "coilX": "0"}, {**ACP212, "coilY": "nan"}, {**ACP212, "coilY": "inf"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                service.parse_inputs(bad)


class CoilEfficiencyViewTests(SimpleTestCase):
    def test_prediction_in_range(self):
        response = self.client.get(reverse(URL), ACP212)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "success")
        self.assertEqual(data["coil_model"], "ACP212")
        self.assertEqual(data["outside_ranges"], [])
        self.assertAlmostEqual(data["coil_predicted_efficiency_pct"],
                               data["coil_physics_efficiency_pct"] + data["coil_correction_pp"], places=6)

    def test_model_follows_the_inputs(self):
        data = self.client.get(reverse(URL), {"coilX": "16.1", "coilY": "29", "coilT": "0.6", "rxL": "12"}).json()
        self.assertEqual(data["coil_model"], "BHC2504")
        self.assertEqual(data["selection"]["candidates"][0]["coil_model"], "BHC2504")

    def test_page_defaults_are_predicted_with_out_of_range_fields(self):
        data = self.client.get(reverse(URL), PAGE_DEFAULTS).json()
        self.assertEqual(data["status"], "success")
        self.assertTrue(data["outside_ranges"])

    def test_inputs_change_the_prediction(self):
        first = self.client.get(reverse(URL), ACP212).json()["coil_predicted_efficiency_pct"]
        second = self.client.get(reverse(URL), {**ACP212, "rxL": "19"}).json()["coil_predicted_efficiency_pct"]
        self.assertNotEqual(first, second)

    def test_invalid_input_is_rejected(self):
        response = self.client.get(reverse(URL), {**ACP212, "coilT": "-1"})
        self.assertEqual(response.status_code, 400)

    def test_post_is_not_allowed(self):
        self.assertEqual(self.client.post(reverse(URL), ACP212).status_code, 405)

    def test_model_unavailable_returns_503(self):
        with mock.patch.object(service, "predict_coil_efficiency", side_effect=service.ModelUnavailable("x")), \
                self.assertLogs("apps.prediction.views", "ERROR"):
            response = self.client.get(reverse(URL), ACP212)
        self.assertEqual(response.status_code, 503)


class DependencyCheckTests(SimpleTestCase):
    def test_missing_scikit_learn_is_reported_by_name(self):
        import importlib

        real_import = importlib.import_module

        def fake_import(name, *args, **kwargs):
            if name == "sklearn":
                raise ImportError("No module named 'sklearn'")
            return real_import(name, *args, **kwargs)

        with mock.patch.object(importlib, "import_module", side_effect=fake_import):
            with self.assertRaisesMessage(service.ModelUnavailable, "scikit-learn"):
                service._check_dependencies()

    def test_all_packages_present(self):
        service._check_dependencies()
