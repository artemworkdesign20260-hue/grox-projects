import ast
import unittest
from pathlib import Path


PROJECT = Path(__file__).resolve().parents[1] / "generated_projects" / "order_1049_f9ffcb" / "main.py"


class ClearCommandPermissionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tree = ast.parse(PROJECT.read_text(encoding="utf-8"))

    def test_clear_checks_effective_channel_permissions(self):
        clear = next(
            node for node in self.tree.body
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "clear"
        )
        assignments = [
            node for node in ast.walk(clear)
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "user_channel_permissions"
                for target in node.targets
            )
        ]
        self.assertEqual(len(assignments), 1)
        self.assertEqual(
            ast.unparse(assignments[0].value),
            "interaction.channel.permissions_for(interaction.user)",
        )
        attributes = [
            ast.unparse(node)
            for node in ast.walk(clear)
            if isinstance(node, ast.Attribute)
        ]
        self.assertIn("user_channel_permissions.manage_messages", attributes)

    def test_clear_does_not_use_server_only_permission_for_user(self):
        clear = next(
            node for node in self.tree.body
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "clear"
        )
        expressions = [
            ast.unparse(node)
            for node in ast.walk(clear)
            if isinstance(node, ast.Attribute)
        ]
        self.assertNotIn(
            "interaction.user.guild_permissions.manage_messages",
            expressions,
        )


if __name__ == "__main__":
    unittest.main()
