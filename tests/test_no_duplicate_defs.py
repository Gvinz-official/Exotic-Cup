import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_no_module_defines_a_top_level_function_twice():
    """Вторая def с тем же именем молча подменяет первую — так однажды сломались вызовы Telegram."""
    dupes = []
    for path in ROOT.glob("*.py"):
        seen = set()
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if node.name in seen:
                    dupes.append(f"{path.name}:{node.name}")
                seen.add(node.name)
    assert dupes == []
