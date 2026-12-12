import ast
import unittest
from pathlib import Path


PROJECT = Path("generated_projects/order_1049_f9ffcb")
SOURCE = PROJECT / "main.py"


class GeneratedBotRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tree = ast.parse(SOURCE.read_text(encoding="utf-8"), filename=str(SOURCE))
        cls.functions = {
            node.name: node
            for node in cls.tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }

    def test_on_message_finally_only_releases_admission_counters(self):
        handler = self.functions["on_message"]
        finalizers = [
            node
            for node in ast.walk(handler)
            if isinstance(node, ast.Try) and node.finalbody
        ]
        self.assertTrue(finalizers, "on_message must have a cleanup finally block")
        cleanup = max(finalizers, key=lambda node: node.lineno).finalbody
        cleanup_text = ast.unparse(ast.Module(body=cleanup, type_ignores=[]))
        self.assertIn("ACTIVE_CHAT_REQUESTS", cleanup_text)
        self.assertIn("ACTIVE_CHAT_COUNTS", cleanup_text)
        self.assertNotIn("message.reply", cleanup_text)
        self.assertNotIn("logging.exception", cleanup_text)

    def test_readiness_endpoint_is_registered(self):
        start_server = self.functions["start_health_server"]
        calls = [
            node
            for node in ast.walk(start_server)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_get"
        ]
        routes = [ast.literal_eval(node.args[0]) for node in calls if node.args]
        self.assertIn("/", routes)
        self.assertIn("/readyz", routes)


    def test_trim_chat_history_enforces_message_limit(self):
        function = self.functions["trim_chat_history"]
        isolated = ast.Module(body=[function], type_ignores=[])
        namespace = {"MAX_HISTORY_MESSAGES": 8, "MAX_HISTORY_CHARS": 8000}
        exec(compile(ast.fix_missing_locations(isolated), str(SOURCE), "exec"), namespace)
        history = [{"role": "user", "content": str(index)} for index in range(11)]
        namespace["trim_chat_history"](history)
        self.assertEqual(len(history), 8)
        self.assertEqual(history[0]["content"], "3")

    def test_trim_chat_history_enforces_character_budget(self):
        function = self.functions["trim_chat_history"]
        isolated = ast.Module(body=[function], type_ignores=[])
        namespace = {"MAX_HISTORY_MESSAGES": 8, "MAX_HISTORY_CHARS": 10}
        exec(compile(ast.fix_missing_locations(isolated), str(SOURCE), "exec"), namespace)
        history = [
            {"role": "user", "content": "123456"},
            {"role": "assistant", "content": "abcdef"},
            {"role": "user", "content": "xy"},
        ]
        namespace["trim_chat_history"](history)
        self.assertEqual(sum(len(item["content"]) for item in history), 8)
        self.assertEqual(history[0]["content"], "abcdef")

    def test_guild_removed_during_sync_is_not_retained_as_synced(self):
        function = self.functions["sync_and_record_guild"]
        source = ast.unparse(function)
        self.assertIn("guild.id in current_guild_ids", source)
        self.assertIn("SYNCED_GUILD_IDS.discard(guild.id)", source)

    def test_chat_admission_limit_is_positive_and_finite(self):
        values = {}
        for node in self.tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                try:
                    values[node.targets[0].id] = ast.literal_eval(node.value)
                except (ValueError, TypeError):
                    pass
        self.assertGreater(values["MAX_ACTIVE_CHAT_REQUESTS"], 0)
        self.assertEqual(values["MAX_ACTIVE_CHAT_REQUESTS"], 32)


if __name__ == "__main__":
    unittest.main()
