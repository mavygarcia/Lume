import os
import tempfile
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
APP_PATH = PROJECT_ROOT / "app.py"
FOCUS_CSV = (
    b"id_bdq,foco_id,lat,lon,data_pas,pais,estado,municipio,bioma\n"
    b"1,a,-12,-38,2024-01-01 10:00:00,Brasil,BAHIA,SALVADOR,Caatinga\n"
    b"2,b,-12,-38,2024-01-02 10:00:00,Brasil,BAHIA,SALVADOR,Caatinga\n"
    b"3,c,-16,-49,2024-01-01 10:00:00,Brasil,GOIAS,GOIANIA,Cerrado\n"
    b"4,d,-1,-48,2025-01-01 10:00:00,Brasil,PARA,BELEM,Amazonia\n"
)
SISAM_CSV = (
    b"Posicao,Data,MP2.5\n"
    b"1,01/01/2024,12.5\n"
    b"2,02/01/2024,18.0\n"
    b"3,03/01/2024,9.0\n"
)


class FrontendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.previous_output_dir = os.environ.get("FOCOS_OUTPUT_DIR")
        cls.test_output = tempfile.TemporaryDirectory(prefix="focos_frontend_tests_")
        os.environ["FOCOS_OUTPUT_DIR"] = cls.test_output.name

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.previous_output_dir is None:
            os.environ.pop("FOCOS_OUTPUT_DIR", None)
        else:
            os.environ["FOCOS_OUTPUT_DIR"] = cls.previous_output_dir
        cls.test_output.cleanup()

    def run_app(self) -> AppTest:
        return AppTest.from_file(str(APP_PATH), default_timeout=120).run()

    def upload_focus_csv(self, app: AppTest) -> AppTest:
        app.radio[0].set_value("Enviar CSV do INPE").run()
        app.file_uploader[0].upload("focos_teste.csv", FOCUS_CSV, "text/csv").run()
        return app

    def test_project_catalog_displays_years_and_all_states(self) -> None:
        app = self.run_app()
        self.assertFalse(app.exception, app.exception)
        self.assertEqual([int(year) for year in app.selectbox[0].options], [2024, 2025])
        self.assertEqual(len(app.multiselect[0].options), 27)

    def test_focus_and_sisam_upload_generate_comparison_and_keep_downloaded_results(self) -> None:
        app = self.upload_focus_csv(self.run_app())
        self.assertFalse(app.exception, app.exception)
        self.assertEqual([int(year) for year in app.selectbox[0].options], [2024, 2025])
        self.assertEqual(set(app.multiselect[0].options), {"BAHIA", "GOIAS"})

        app.selectbox[0].set_value(2025).run()
        self.assertEqual(app.multiselect[0].options, ["PARA"])
        app.selectbox[0].set_value(2024).run()
        app.multiselect[0].set_value(["BAHIA", "GOIAS"]).run()

        app.file_uploader[1].upload("sisam_bahia.csv", SISAM_CSV, "text/csv").run()
        app.selectbox[1].set_value("BAHIA (estado)").run()
        app.button[0].click().run()
        self.assertFalse(app.exception, app.exception)

        analysis = app.session_state["last_analysis"]
        self.assertEqual(len(analysis["results"]), 2)
        self.assertNotIn("_", analysis["results"][0]["relatorio_md"])
        facts_by_state = {
            result["fatos"]["regiao"]: result["fatos"]
            for result in analysis["results"]
        }
        self.assertEqual(facts_by_state["BAHIA"]["total_focos"], 2)
        self.assertAlmostEqual(facts_by_state["BAHIA"]["qualidade_ar"]["mp_medio"], 13.1667, places=3)
        self.assertTrue(facts_by_state["GOIAS"]["qualidade_ar"])
        self.assertTrue(Path(analysis["comparison_path"]).is_file())

        csv_download = app.get("download_button")[0]
        csv_download.click().run()
        self.assertFalse(app.exception, app.exception)
        self.assertEqual(len(app.dataframe), 1)
        self.assertEqual(len(app.session_state["last_analysis"]["results"]), 2)
        self.assertFalse((PROJECT_ROOT / "dados" / "focos_teste.csv").exists())

    def test_municipality_menu_uses_uploaded_inpe_catalog(self) -> None:
        app = self.upload_focus_csv(self.run_app())
        app.radio[1].set_value("Municípios").run()
        app.multiselect[0].set_value(["GOIAS"]).run()
        city_label = f"GOIANIA {chr(8212)} GOIAS"
        self.assertEqual(app.multiselect[1].options, [city_label])
        app.multiselect[1].set_value([city_label]).run()
        app.button[0].click().run()

        self.assertFalse(app.exception, app.exception)
        result = app.session_state["last_analysis"]["results"][0]["fatos"]
        self.assertEqual(result["tipo_regiao"], "municipio")
        self.assertEqual(result["total_focos"], 1)

    def test_invalid_inpe_csv_shows_actionable_error(self) -> None:
        app = self.run_app()
        app.radio[0].set_value("Enviar CSV do INPE").run()
        app.file_uploader[0].upload("arquivo_invalido.csv", b"coluna_a,coluna_b\n1,2\n", "text/csv").run()

        self.assertFalse(app.exception, app.exception)
        self.assertTrue(any("estado, municipio" in item.value for item in app.error))


if __name__ == "__main__":
    unittest.main()
