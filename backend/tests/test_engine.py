import unittest

from engine import analyze_code


class AnalyzerRegressionTests(unittest.TestCase):
    def test_interactive_menu_loop_is_not_reported_as_nested_data_loop(self):
        source = """
while True:
    choice = input("Choice: ")
    if choice == "2":
        for item in get_items():
            print(item)
    elif choice == "5":
        break
"""
        report = analyze_code(source, "app.py")
        self.assertFalse(any("Nested" in item["title"] for item in report["findings"]))

    def test_real_nested_data_loops_are_reported(self):
        source = """
for student in students:
    for assignment in assignments:
        print(student, assignment)
"""
        report = analyze_code(source, "logic.py")
        self.assertTrue(any(item["title"] == "Nested data-processing loop" for item in report["findings"]))

    def test_sqlite_connection_context_manager_warning(self):
        source = """
import sqlite3

class Repository:
    def _connect(self):
        connection = sqlite3.connect("data.db")
        return connection

    def fetch(self):
        with self._connect() as connection:
            return connection.execute("SELECT 1").fetchone()
"""
        report = analyze_code(source, "repository.py")
        self.assertTrue(any(item["title"] == "SQLite connection may not be closed" for item in report["findings"]))

    def test_parameterized_sql_is_not_flagged(self):
        source = """
cursor.execute("SELECT * FROM users WHERE id = ?", (user_id,))
"""
        report = analyze_code(source, "repository.py")
        self.assertFalse(any(item["title"] == "Potential SQL injection through dynamic query" for item in report["findings"]))

    def test_dynamic_sql_is_flagged(self):
        source = """
cursor.execute(f"SELECT * FROM users WHERE name = '{name}'")
"""
        report = analyze_code(source, "repository.py")
        self.assertTrue(any(item["title"] == "Potential SQL injection through dynamic query" for item in report["findings"]))

    def test_risk_percentage_is_returned(self):
        report = analyze_code(
            "def risky(value):\\n    return eval(value)\\n",
            "service.py",
            "Protect the application from security risks",
        )
        finding = next(item for item in report["findings"] if item["title"] == "Dynamic code execution")
        self.assertGreaterEqual(finding["risk_score"], 1)
        self.assertLessEqual(finding["risk_score"], 99)
        self.assertIn("not a calibrated probability", finding["risk_score_note"])

    def test_text_analysis_reports_eight_line_batches(self):
        source = "\n".join(["value = 1"] * 17)
        report = analyze_code(source, "sample.py")
        self.assertEqual(report["analysis_batch_size"], 8)
        self.assertEqual(report["analysis_batches"], 3)

    def test_cross_file_context_is_attached(self):
        context = {"symbol_files": {"customer_id": ["service.py", "src/api.ts"]}, "file_symbols": {"service.py": ["customer_id"]}}
        report = analyze_code(
            "def load(customer_id):\n    return eval(customer_id)\n",
            "service.py",
            project_context=context,
        )
        finding = next(item for item in report["findings"] if item["title"] == "Dynamic code execution")
        self.assertIn("src/api.ts", finding["related_files"])

    def test_ml_severity_model_reports_safe_fallback_or_model_status(self):
        from ml_risk_model import get_risk_model, predict_severity

        model, status = get_risk_model()
        self.assertIn("available", status)
        self.assertIn("training_examples", status)
        if model is not None:
            prediction = predict_severity(
                "Potential SQL injection through a dynamically constructed query"
            )
            self.assertIsNotNone(prediction)
            self.assertIn(prediction["predicted_severity"], {"critical", "high", "medium", "low"})


if __name__ == "__main__":
    unittest.main()
