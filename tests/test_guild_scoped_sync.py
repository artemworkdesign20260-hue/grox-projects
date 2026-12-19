import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PROJECTS = (
    "order_1036_5f93a8",
    "order_1039_f9daf5",
)


def load_tree(project):
    path = ROOT / "generated_projects" / project / "main.py"
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def find_async_function(tree, name):
    return next(
        node for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == name
    )


def calls_named(node, name):
    return [
        child for child in ast.walk(node)
        if isinstance(child, ast.Call)
        and (
            (isinstance(child.func, ast.Name) and child.func.id == name)
            or (isinstance(child.func, ast.Attribute) and child.func.attr == name)
        )
    ]


class GuildScopedCommandSyncTests(unittest.TestCase):
    def test_no_project_uses_application_wide_sync(self):
        for project in PROJECTS:
            with self.subTest(project=project):
                tree = load_tree(project)
                sync_calls = calls_named(tree, "sync")
                self.assertTrue(sync_calls, "expected a command sync call")
                self.assertTrue(
                    all(any(keyword.arg == "guild" for keyword in call.keywords)
                        for call in sync_calls),
                    "every CommandTree.sync call must specify guild=",
                )

    def test_sync_helper_copies_and_syncs_commands_for_one_guild(self):
        for project in PROJECTS:
            with self.subTest(project=project):
                tree = load_tree(project)
                helper = find_async_function(tree, "sync_guild_commands")
                copy_calls = calls_named(helper, "copy_global_to")
                sync_calls = calls_named(helper, "sync")
                self.assertTrue(copy_calls)
                self.assertTrue(sync_calls)
                self.assertTrue(
                    any(keyword.arg == "guild" for keyword in copy_calls[0].keywords)
                )
                self.assertTrue(
                    any(keyword.arg == "guild" for keyword in sync_calls[0].keywords)
                )

    def test_on_ready_syncs_every_joined_guild_before_marking_ready(self):
        for project in PROJECTS:
            with self.subTest(project=project):
                tree = load_tree(project)
                ready = find_async_function(tree, "on_ready")
                guild_loops = [
                    node for node in ast.walk(ready)
                    if isinstance(node, ast.For)
                    and isinstance(node.iter, ast.Attribute)
                    and node.iter.attr == "guilds"
                ]
                self.assertTrue(guild_loops, "on_ready must iterate over joined guilds")
                self.assertTrue(
                    any(call.func.id == "sync_guild_commands"
                        for call in ast.walk(guild_loops[0])
                        if isinstance(call, ast.Call)
                        and isinstance(call.func, ast.Name)),
                    "each guild must be synchronized through the shared helper",
                )
                false_assignments = [
                    node for node in ast.walk(ready)
                    if isinstance(node, ast.Assign)
                    and any(isinstance(target, ast.Name)
                            and target.id == "commands_synced"
                            for target in node.targets)
                    and isinstance(node.value, ast.Constant)
                    and node.value.value is False
                ]
                true_assignments = [
                    node for node in ast.walk(ready)
                    if isinstance(node, ast.Assign)
                    and any(isinstance(target, ast.Name)
                            and target.id == "commands_synced"
                            for target in node.targets)
                    and isinstance(node.value, ast.Constant)
                    and node.value.value is True
                ]
                self.assertTrue(false_assignments)
                self.assertTrue(true_assignments)
                self.assertLess(false_assignments[0].lineno, true_assignments[0].lineno)

    def test_new_guild_event_uses_the_same_sync_helper(self):
        for project in PROJECTS:
            with self.subTest(project=project):
                tree = load_tree(project)
                joined = find_async_function(tree, "on_guild_join")
                self.assertTrue(
                    calls_named(joined, "sync_guild_commands"),
                    "on_guild_join must immediately sync the new guild",
                )


if __name__ == "__main__":
    unittest.main()
