from unittest import mock

from django.test import SimpleTestCase
from django.urls import reverse

from apps.prediction import service
from apps.prediction.coil_defaults import DEFAULT_MODEL, FIXED_SETTINGS, MODELS, NOMINAL_INPUTS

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

    def test_selected_model_is_used_even_when_another_is_closer(self):
        # 厚度 0.5 時自動挑選不會選 ACP925（鎖定 0.6）；指定 ACP925 時必須用 ACP925
        values = {"coilX": "41.4", "coilY": "29.4", "coilT": "0.5", "rxL": "18"}
        self.assertNotEqual(self.client.get(reverse(URL), values).json()["coil_model"], "ACP925")
        data = self.client.get(reverse(URL), {**values, "coil_model": "ACP925"}).json()
        self.assertEqual(data["status"], "success")
        self.assertEqual(data["coil_model"], "ACP925")
        self.assertEqual([c["coil_model"] for c in data["selection"]["candidates"]], ["ACP925"])

    def test_default_model_nominal_inputs(self):
        values = {name: str(value) for name, value in nominal(DEFAULT_MODEL).items()}
        data = self.client.get(reverse(URL), {**values, "coil_model": DEFAULT_MODEL}).json()
        self.assertEqual(data["coil_model"], "ACP925")
        self.assertEqual(data["selection"]["distance"], 0)
        self.assertEqual(data["outside_ranges"], [])

    def test_selected_model_predicts_with_its_locked_value_and_reports_it(self):
        # BHC2504 鎖定 coilT=0.6；輸入 0.7 時仍輸出預測，改用 0.6 並回報
        values = {name: str(value) for name, value in nominal("BHC2504").items()}
        response = self.client.get(reverse(URL), {**values, "coilT": "0.7", "coil_model": "BHC2504"})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["coil_model"], "BHC2504")
        self.assertIsNotNone(data["coil_predicted_efficiency_pct"])
        self.assertEqual(data["fixed_overrides"], [{"field": "coilT", "input": 0.7, "used": 0.6}])

    def test_selected_model_predicts_far_outside_its_ranges(self):
        data = self.client.get(reverse(URL), {**PAGE_DEFAULTS, "coilX": "60", "coilY": "30", "coil_model": DEFAULT_MODEL}).json()
        self.assertEqual(data["status"], "success")
        self.assertIsNotNone(data["coil_predicted_efficiency_pct"])
        self.assertIn("coilX", data["outside_ranges"])

    def test_too_small_outer_size_reports_the_field_and_minimum(self):
        # ACP925：內孔 32.8 mm → 長 X外需大於 32.8 mm
        response = self.client.get(reverse(URL), {"coil_model": "ACP925", "coilX": "32", "coilY": "30",
                                                  "coilT": "0.7", "rxL": "20"})
        self.assertEqual(response.status_code, 422)
        message = response.json()["message"]
        self.assertIn("長 X外需大於 32.8 mm", message)
        self.assertIn("目前為 32 mm", message)
        self.assertNotIn("寬 Y外", message)

    def test_geometry_problems_lists_each_incompatible_field(self):
        _, _, defaults = service._load()
        problems = service.geometry_problems("ACP925", {"coilX": 32, "coilY": 20, "coilT": 0.6, "rxL": 17},
                                             defaults)
        self.assertEqual([p.split("（")[0].split(" mm")[0] for p in problems],
                         ["長 X外需大於 32.8", "寬 Y外需大於 20.8", "圓角固定為 12.8"])
        self.assertEqual(service.geometry_problems("ACP925", {"coilX": 42.4, "coilY": 30}, defaults), [])

    def test_input_limits_bound_all_four_fields(self):
        limits = service.input_limits()
        self.assertEqual(set(limits), set(MODELS))
        acp925 = limits["ACP925"]
        # ACP925：外長／外寬公差、規格書感值 17 μH ±10%；厚度固定 0.6 → 上下限相同
        self.assertEqual((acp925["coilX"]["min"], acp925["coilX"]["max"]), (40.7, 42.1))
        self.assertEqual((acp925["coilY"]["min"], acp925["coilY"]["max"]), (28.7, 30.1))
        self.assertEqual((acp925["rxL"]["min"], acp925["rxL"]["max"]), (15.3, 18.7))
        self.assertEqual(acp925["coilT"], {"min": 0.6, "max": 0.6, "min_inclusive": True, "fixed": True,
                                           "reason": "模型固定值"})
        self.assertEqual(limits["ACP367"]["coilY"]["max"], 24.35)
        self.assertTrue(limits["ACP367"]["coilY"]["fixed"])
        self.assertNotIn("coilT", limits["ACP367"])  # ACP367 不使用厚度
        # 上下限不帶浮點尾數（18.400000000000002 會讓瀏覽器 number 欄位按上鍵卡在 18.4）
        self.assertEqual((limits["ACP569"]["coilY"]["min"], limits["ACP569"]["coilY"]["max"]), (18.4, 18.8))
        self.assertEqual(limits["ACP569"]["coilT"]["min"], 0.7)
        for model in MODELS:
            for name, rule in limits[model].items():
                for key in ("min", "max"):
                    if rule[key] is None:
                        continue
                    with self.subTest(model=model, field=name, bound=key):
                        self.assertEqual(rule[key], round(rule[key], 6))
        # 每個型號的名目值都在範圍內（選擇型號後不會一開始就是紅字）
        for model in MODELS:
            for name, rule in limits[model].items():
                value = NOMINAL_INPUTS[model][name]
                with self.subTest(model=model, field=name):
                    self.assertGreaterEqual(value, rule["min"] - 1e-9)
                    self.assertLessEqual(value, rule["max"] + 1e-9)
        # 範圍內的尺寸不會被模型以幾何理由拒絕
        _, _, defaults = service._read_schemas()
        self.assertEqual(service.geometry_problems("ACP925", {"coilX": 40.7, "coilY": 28.7}, defaults), [])

    def test_input_limits_without_inference_packages(self):
        with mock.patch.object(service, "_load", side_effect=service.ModelUnavailable("x")):
            limits = service.input_limits()
        self.assertTrue(limits["ACP925"]["coilT"]["fixed"])
        self.assertEqual(limits["ACP925"]["coilX"]["min"], 40.7)

    def test_unknown_model_is_rejected(self):
        response = self.client.get(reverse(URL), {**ACP212, "coil_model": "XYZ"})
        self.assertEqual(response.status_code, 400)

    def test_model_unavailable_returns_503(self):
        with mock.patch.object(service, "predict_coil_efficiency", side_effect=service.ModelUnavailable("x")), \
                self.assertLogs("apps.prediction.views", "ERROR"):
            response = self.client.get(reverse(URL), ACP212)
        self.assertEqual(response.status_code, 503)



class PredictionAccuracyTests(SimpleTestCase):
    """A-04：模型最終版的預測結果自帶 accuracy（各型號啟用版本 metrics.json 的留一驗證 MAE）。"""

    def test_every_model_prediction_carries_its_own_metrics(self):
        import json

        gateway, _, _ = service._load()
        for model in MODELS:
            with self.subTest(model=model):
                result = service.predict_coil_efficiency(nominal(model), model)
                self.assertEqual(result["status"], "success")
                metrics = json.loads((gateway.bound_folder(model) / "metrics.json").read_text(encoding="utf-8"))
                accuracy = result["accuracy"]
                self.assertEqual(accuracy["n"], metrics["n"])
                self.assertEqual(accuracy["ai_corrected"]["mae_pp"], metrics["xgboost_delta"]["mae_pp"])
                self.assertEqual(accuracy["formula_only"]["mae_pp"], metrics["formula"]["mae_pp"])
                self.assertTrue(accuracy["statement_zh"].startswith("精度聲明："))

    def test_acp925_uses_the_final_model_version(self):
        result = service.predict_coil_efficiency(nominal("ACP925"), "ACP925")
        self.assertEqual(result["model_id"], "acp925-synthetic-delta-v1-f5bb48ec92f1")
        self.assertEqual(result["accuracy"]["n"], 100)

    def test_api_returns_accuracy(self):
        values = {name: str(value) for name, value in nominal("ACP212").items()}
        data = self.client.get(reverse(URL), {**values, "coil_model": "ACP212"}).json()
        self.assertEqual(data["status"], "success")
        self.assertIn("MAE", data["accuracy"]["statement_zh"])
        self.assertGreater(data["accuracy"]["ai_corrected"]["mae_pp"], 0)

    def test_prediction_without_accuracy_is_refused(self):
        gateway, _, _ = service._load()
        real = gateway.predict

        def without_accuracy(request):
            return {**real(request), "accuracy": None}

        with mock.patch.object(gateway, "predict", side_effect=without_accuracy), \
                self.assertRaisesMessage(service.ModelUnavailable, "精度聲明"):
            service.predict_coil_efficiency(nominal("ACP212"), "ACP212")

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
