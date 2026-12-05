import ast
import builtins
import sys
from pathlib import Path

BUILTINS = set(dir(builtins))

def check_undefined(file_path: Path):
    source = file_path.read_text(encoding="utf-8", errors="ignore")
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        return [f"SyntaxError: {e}"]

    # Collect module-level names (imports, functions, classes, assignments)
    module_names = set(BUILTINS)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            module_names.add(node.name)
        elif isinstance(node, ast.Import):
            for a in node.names:
                module_names.add(a.asname or a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                module_names.add(a.asname or a.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                for n in ast.walk(t):
                    if isinstance(n, ast.Name):
                        module_names.add(n.id)

    issues = []
    # Now check functions
    for func in ast.walk(tree):
        if isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            local_names = set()
            for arg in func.args.args + func.args.kwonlyargs:
                local_names.add(arg.arg)
            if func.args.vararg:
                local_names.add(func.args.vararg.arg)
            if func.args.kwarg:
                local_names.add(func.args.kwarg.arg)
            for stmt in ast.walk(func):
                if isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.For, ast.With, ast.NamedExpr)):
                    for n in ast.walk(stmt):
                        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Param)):
                            local_names.add(n.id)
                elif isinstance(stmt, (ast.Import, ast.ImportFrom)):
                    for a in stmt.names:
                        local_names.add(a.asname or a.name.split(".")[0])
                elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    local_names.add(stmt.name)

            for n in ast.walk(func):
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                    var = n.id
                    if var not in module_names and var not in local_names and not var.startswith("_"):
                        issues.append(f"{file_path.name}:{n.lineno}: undefined variable '{var}' in function '{func.name}'")
    return issues

for f in Path("backend/app").rglob("*.py"):
    res = check_undefined(f)
    if res:
        for r in res:
            print(r)
