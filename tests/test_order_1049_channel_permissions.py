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


    def test_ai_replies_disable_all_discord_mentions(self):
        handler = next(
            node for node in self.tree.body
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "on_message"
        )
        calls = [
            node for node in ast.walk(handler)
            if isinstance(node, ast.Call)
            and ast.unparse(node.func) == "message.reply"
            and node.args
            and ast.unparse(node.args[0]) == "answer"
        ]
        self.assertEqual(len(calls), 1)
        keywords = {keyword.arg: ast.unparse(keyword.value) for keyword in calls[0].keywords}
        self.assertEqual(
            keywords.get("allowed_mentions"),
            "discord.AllowedMentions.none()",
        )

    def test_poll_question_cannot_trigger_discord_mentions(self):
        poll = next(
            node for node in self.tree.body
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "poll"
        )
        calls = [
            node for node in ast.walk(poll)
            if isinstance(node, ast.Call)
            and ast.unparse(node.func) == "interaction.followup.send"
            and node.args
            and isinstance(node.args[0], ast.JoinedStr)
            and any(
                isinstance(part, ast.FormattedValue)
                and isinstance(part.value, ast.Name)
                and part.value.id == "question"
                for part in node.args[0].values
            )
        ]
        self.assertEqual(len(calls), 1)
        keywords = {keyword.arg: ast.unparse(keyword.value) for keyword in calls[0].keywords}
        self.assertEqual(
            keywords.get("allowed_mentions"),
            "discord.AllowedMentions.none()",
        )


if __name__ == "__main__":
    unittest.main()
