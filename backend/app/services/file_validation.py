"""Comprehensive multi-language file validation for atomic code generation.

Validates source code and configuration files before they are committed to
the workspace or checkpointed. Rejects truncated, malformed, or syntactically
invalid responses.
"""

from __future__ import annotations

import ast
import html.parser
import json
from pathlib import Path
from typing import Any

try:
    import tomllib
except ImportError:
    try:
        import tomli as tomllib  # type: ignore
    except ImportError:
        tomllib = None

try:
    import yaml
except ImportError:
    yaml = None


class _HTMLValidator(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tag_stack: list[str] = []
        self.errors: list[str] = []
        self._self_closing = {
            "area", "base", "br", "col", "embed", "hr", "img", "input",
            "link", "meta", "param", "source", "track", "wbr", "!doctype"
        }

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lowered = tag.lower()
        if lowered not in self._self_closing:
            self.tag_stack.append(lowered)

    def handle_endtag(self, tag: str) -> None:
        lowered = tag.lower()
        if lowered in self._self_closing:
            return
        if self.tag_stack and self.tag_stack[-1] == lowered:
            self.tag_stack.pop()
        elif lowered in self.tag_stack:
            # Pop until matching tag
            while self.tag_stack and self.tag_stack[-1] != lowered:
                unclosed = self.tag_stack.pop()
                self.errors.append(f"Unclosed tag <{unclosed}> before </{lowered}>")
            if self.tag_stack:
                self.tag_stack.pop()
        else:
            self.errors.append(f"Unexpected closing tag </{lowered}> with no matching opening tag")


def _validate_balanced_brackets(content: str, lang: str = "code") -> list[str]:
    """Check balanced braces, brackets, and parentheses ignoring strings and comments."""
    errors: list[str] = []
    stack: list[tuple[str, int]] = []  # (bracket, line_number)
    pairs = {")": "(", "}": "{", "]": "["}
    
    in_single_quote = False
    in_double_quote = False
    in_backtick = False
    in_line_comment = False
    in_block_comment = False
    
    line_no = 1
    i = 0
    n = len(content)
    
    while i < n:
        ch = content[i]
        
        if ch == "\n":
            line_no += 1
            in_line_comment = False
            # In JS/CSS/Python single-line string literals cannot cross unescaped newlines
            if not (i > 0 and content[i-1] == "\\"):
                in_single_quote = False
                in_double_quote = False
            i += 1
            continue

        # Handle comments
        if not in_single_quote and not in_double_quote and not in_backtick:
            if not in_block_comment and i + 1 < n and content[i:i+2] == "//":
                in_line_comment = True
                i += 2
                continue
            if not in_line_comment and i + 1 < n and content[i:i+2] == "/*":
                in_block_comment = True
                i += 2
                continue
            if in_block_comment and i + 1 < n and content[i:i+2] == "*/":
                in_block_comment = False
                i += 2
                continue

        if in_line_comment or in_block_comment:
            i += 1
            continue

        # Handle quotes (with escape check)
        escaped = i > 0 and content[i-1] == "\\" and (i < 2 or content[i-2] != "\\")
        if not escaped:
            if ch == "'" and not in_double_quote and not in_backtick:
                in_single_quote = not in_single_quote
            elif ch == '"' and not in_single_quote and not in_backtick:
                in_double_quote = not in_double_quote
            elif ch == "`" and not in_single_quote and not in_double_quote:
                in_backtick = not in_backtick

        if in_single_quote or in_double_quote or in_backtick:
            i += 1
            continue

        # Bracket checking
        if ch in "({[":
            stack.append((ch, line_no))
        elif ch in ")}]":
            expected = pairs[ch]
            if not stack:
                errors.append(f"Line {line_no}: unmatched closing '{ch}'")
            elif stack[-1][0] != expected:
                opening, open_line = stack.pop()
                errors.append(f"Line {line_no}: mismatched '{ch}', expected closing for '{opening}' from line {open_line}")
            else:
                stack.pop()

        i += 1

    if in_single_quote or in_double_quote or in_backtick:
        errors.append(f"Unterminated string literal at end of file")

    while stack:
        opening, open_line = stack.pop()
        errors.append(f"Line {open_line}: unclosed '{opening}'")

    return errors


def _line_excerpt(content: str, lineno: int | None, context_lines: int = 5) -> str:
    lines = content.splitlines()
    if not lines:
        return ""
    if not lineno:
        selected = range(min(len(lines), 12))
    else:
        selected = range(max(0, lineno - context_lines - 1), min(len(lines), lineno + context_lines))
    return "\n".join(f"{idx + 1}: {lines[idx]}" for idx in selected)


def parse_python_ast_diagnostic(path: str, content: str) -> dict[str, Any] | None:
    """Parse Python source with `ast.parse` and return structured syntax error details on failure."""
    clean_path = path.replace("\\", "/").strip()
    try:
        ast.parse(content, filename=clean_path)
        return None
    except SyntaxError as exc:
        lineno = int(exc.lineno or 1)
        offset = int(exc.offset or 0)
        msg = str(exc.msg or "invalid syntax")
        text = f"{clean_path}: Python syntax error at line {lineno}: {msg}"
        return {
            "ok": False,
            "path": clean_path,
            "line": lineno,
            "offset": offset,
            "end_lineno": getattr(exc, "end_lineno", None),
            "end_offset": getattr(exc, "end_offset", None),
            "message": text,
            "raw_msg": msg,
            "offending_line": (exc.text or "").rstrip("\r\n"),
            "excerpt": _line_excerpt(content, lineno),
            "text": text,
        }
    except Exception as exc:
        text = f"{clean_path}: Python parse error: {exc}"
        return {
            "ok": False,
            "path": clean_path,
            "line": 1,
            "offset": 0,
            "end_lineno": None,
            "end_offset": None,
            "message": text,
            "raw_msg": str(exc),
            "offending_line": "",
            "excerpt": _line_excerpt(content, 1),
            "text": text,
        }


def _scan_python_delimiters(content: str, up_to_line: int | None = None) -> tuple[list[tuple[str, int, int]], list[tuple[str, int, int]]]:
    """Scan Python delimiters `(`, `[`, `{` outside strings and `#` comments.

    Returns:
        (unclosed_openers, unmatched_closers) where each item is (char, line_no, col_idx).
    """
    open_to_close = {"(": ")", "[": "]", "{": "}"}
    close_to_open = {")": "(", "]": "[", "}": "{"}
    stack: list[tuple[str, int, int]] = []
    unmatched: list[tuple[str, int, int]] = []

    i = 0
    n = len(content)
    line_no = 1
    line_start = 0
    in_quote: str | None = None

    while i < n:
        if up_to_line is not None and line_no > up_to_line:
            break
        ch = content[i]
        if ch == "\n":
            line_no += 1
            line_start = i + 1
            if in_quote in {"'", '"'}:
                if not (i > 0 and content[i - 1] == "\\"):
                    in_quote = None
            i += 1
            continue

        if in_quote is not None:
            if ch == "\\":
                i += 2
                continue
            if len(in_quote) == 3 and content[i : i + 3] == in_quote:
                in_quote = None
                i += 3
                continue
            if len(in_quote) == 1 and ch == in_quote:
                in_quote = None
                i += 1
                continue
            i += 1
            continue

        # Not inside a string
        if ch == "#":
            # Skip to end of line
            nl = content.find("\n", i)
            if nl == -1:
                break
            i = nl
            continue

        if content[i : i + 3] in {'"""', "'''"}:
            in_quote = content[i : i + 3]
            i += 3
            continue

        if ch in {"'", '"'}:
            in_quote = ch
            i += 1
            continue

        col_idx = i - line_start
        if ch in open_to_close:
            stack.append((ch, line_no, col_idx))
        elif ch in close_to_open:
            expected_open = close_to_open[ch]
            if not stack:
                unmatched.append((ch, line_no, col_idx))
            elif stack[-1][0] != expected_open:
                unmatched.append((ch, line_no, col_idx))
            else:
                stack.pop()
        i += 1

    return stack, unmatched


def _split_code_and_comment(line: str) -> tuple[str, str]:
    """Split a Python line into `(code_part, comment_part)` respecting quotes."""
    in_quote: str | None = None
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if in_quote is not None:
            if ch == "\\":
                i += 2
                continue
            if len(in_quote) == 3 and line[i : i + 3] == in_quote:
                in_quote = None
                i += 3
                continue
            if len(in_quote) == 1 and ch == in_quote:
                in_quote = None
                i += 1
                continue
            i += 1
            continue
        if line[i : i + 3] in {'"""', "'''"}:
            in_quote = line[i : i + 3]
            i += 3
            continue
        if ch in {"'", '"'}:
            in_quote = ch
            i += 1
            continue
        if ch == "#":
            return line[:i].rstrip(), " " + line[i:]
        i += 1
    return line.rstrip(), ""


def repair_python_syntax_deterministically(
    path: str,
    content: str,
    *,
    max_passes: int = 5,
) -> tuple[str, bool, list[str]]:
    """Repair localized Python syntax errors (extra/missing parentheses/brackets, fence/JSON leakage).

    Only accepts a repair when `ast.parse` succeeds on the full file while preserving valid existing code.
    Returns `(repaired_content, is_valid_ast, repair_notes)`.
    """
    clean_path = path.replace("\\", "/").strip()
    if not content or not content.strip():
        return content, clean_path.endswith("__init__.py"), []

    if parse_python_ast_diagnostic(clean_path, content) is None:
        return content, True, []

    notes: list[str] = []
    working = content

    # Pass 0: Strip accidental markdown code fences wrapping the file
    stripped_ws = working.strip()
    if stripped_ws.startswith("```") and stripped_ws.endswith("```"):
        fence_lines = stripped_ws.splitlines()
        if len(fence_lines) >= 2 and fence_lines[0].startswith("```") and fence_lines[-1].strip() == "```":
            inner = "\n".join(fence_lines[1:-1]) + "\n"
            working = inner
            notes.append(f"{clean_path}: stripped outer markdown code fences")
            if parse_python_ast_diagnostic(clean_path, working) is None:
                return working, True, notes

    open_to_close = {"(": ")", "[": "]", "{": "}"}
    header_Prefixes = ("def ", "async def ", "class ", "if ", "elif ", "for ", "while ", "with ", "except ")

    for _pass_idx in range(max_passes):
        diag = parse_python_ast_diagnostic(clean_path, working)
        if diag is None:
            return working, True, notes

        lineno = int(diag.get("line") or 1)
        offset = int(diag.get("offset") or 0)
        raw_msg = str(diag.get("raw_msg") or "").lower()
        lines = working.splitlines()
        if not lines:
            break
        line_idx = max(0, min(lineno - 1, len(lines) - 1))
        target_line = lines[line_idx]

        candidates: list[tuple[str, str]] = []

        # 1. Extra / unmatched closing delimiter at or near `lineno`
        if (
            "unmatched" in raw_msg
            or "does not match" in raw_msg
            or any(ch in target_line for ch in ")]}")
        ):
            # 1a. Remove character at `offset - 1` if it is a closing delimiter
            for col in (offset - 1, offset):
                if 0 <= col < len(target_line) and target_line[col] in ")]}":
                    closer = target_line[col]
                    new_line = target_line[:col] + target_line[col + 1 :]
                    new_lines = lines[:]
                    if new_line.strip():
                        new_lines[line_idx] = new_line
                    else:
                        new_lines.pop(line_idx)
                    candidates.append(
                        (
                            "\n".join(new_lines) + "\n",
                            f"{clean_path}: removed unmatched '{closer}' at line {lineno}",
                        )
                    )
            # 1b. Try removing trailing/rightmost closing delimiter on `line_idx`
            code_part, comment_part = _split_code_and_comment(target_line)
            for idx_char in range(len(code_part) - 1, -1, -1):
                if code_part[idx_char] in ")]}":
                    closer = code_part[idx_char]
                    new_code = code_part[:idx_char] + code_part[idx_char + 1 :]
                    new_line = (new_code + comment_part).rstrip()
                    new_lines = lines[:]
                    if new_line.strip():
                        new_lines[line_idx] = new_line
                    else:
                        new_lines.pop(line_idx)
                    candidates.append(
                        (
                            "\n".join(new_lines) + "\n",
                            f"{clean_path}: removed extra closing '{closer}' at line {lineno}",
                        )
                    )

        # 2. Missing closing delimiter (`was never closed`, `unexpected eof`, or unclosed stack)
        stack_all, unmatched_all = _scan_python_delimiters(working)
        if unmatched_all:
            u_ch, u_line, u_col = unmatched_all[0]
            u_idx = u_line - 1
            if 0 <= u_idx < len(lines) and 0 <= u_col < len(lines[u_idx]):
                u_target = lines[u_idx]
                new_line = u_target[:u_col] + u_target[u_col + 1 :]
                new_lines = lines[:]
                if new_line.strip():
                    new_lines[u_idx] = new_line
                else:
                    new_lines.pop(u_idx)
                candidates.append(
                    (
                        "\n".join(new_lines) + "\n",
                        f"{clean_path}: removed unmatched '{u_ch}' at line {u_line}",
                    )
                )

        if stack_all or "never closed" in raw_msg or "eof" in raw_msg or "invalid syntax" in raw_msg or "expected ':'" in raw_msg:
            for check_upto in (lineno - 1, lineno, None):
                if check_upto is not None and check_upto < 1:
                    continue
                stk, _ = _scan_python_delimiters(working, up_to_line=check_upto)
                if not stk:
                    continue
                closers_str = "".join(open_to_close[item[0]] for item in reversed(stk))
                single_closer = open_to_close[stk[-1][0]]
                last_open_line = stk[-1][1]
                # Try appending closers at:
                # (a) the line where the delimiter was opened (`last_open_line`),
                # (b) the last non-empty code line before `lineno`,
                # (c) `lineno` itself, and
                # (d) the last non-empty line in the file.
                insert_line_indices: list[int] = []
                for cand_idx in (last_open_line - 1, line_idx - 1, line_idx, len(lines) - 1):
                    if 0 <= cand_idx < len(lines):
                        # Walk back over blank or comment-only lines
                        walk = cand_idx
                        while walk > 0 and (not lines[walk].strip() or lines[walk].strip().startswith("#")):
                            walk -= 1
                        if walk not in insert_line_indices:
                            insert_line_indices.append(walk)

                for ins_idx in insert_line_indices:
                    orig_ln = lines[ins_idx]
                    c_part, cm_part = _split_code_and_comment(orig_ln)
                    # Try appending just the single innermost closer first, then all unclosed closers
                    for to_append in dict.fromkeys([single_closer, closers_str]):
                        # If the line ends with a trailing colon after an unclosed paren, put closer before colon
                        if c_part.endswith(":"):
                            fixed_c = c_part[:-1] + to_append + ":"
                            new_lines = lines[:]
                            new_lines[ins_idx] = fixed_c + cm_part
                            candidates.append(
                                (
                                    "\n".join(new_lines) + "\n",
                                    f"{clean_path}: inserted missing '{to_append}' before ':' at line {ins_idx + 1}",
                                )
                            )
                        new_lines = lines[:]
                        new_lines[ins_idx] = c_part + to_append + cm_part
                        candidates.append(
                            (
                                "\n".join(new_lines) + "\n",
                                f"{clean_path}: closed missing '{to_append}' at line {ins_idx + 1}",
                            )
                        )
                        # If the opener line is a def/class/if/for header lacking `:`, also try `to_append + ":"`
                        open_ln_stripped = lines[last_open_line - 1].lstrip()
                        if open_ln_stripped.startswith(header_Prefixes) and not c_part.endswith(":"):
                            new_lines_colon = lines[:]
                            new_lines_colon[ins_idx] = c_part + to_append + ":" + cm_part
                            candidates.append(
                                (
                                    "\n".join(new_lines_colon) + "\n",
                                    f"{clean_path}: closed missing '{to_append}:' at line {ins_idx + 1}",
                                )
                            )

        # Evaluate candidates: immediately accept if full AST parses cleanly
        applied_step = False
        for cand_text, cand_note in candidates:
            if parse_python_ast_diagnostic(clean_path, cand_text) is None:
                notes.append(cand_note)
                return cand_text, True, notes

        # If multiple syntax errors exist in the file, accept a candidate that resolves the error at `lineno`
        # and either advances the first syntax error line number forward or reduces total unclosed/unmatched delimiters
        before_imbalance = len(stack_all) + len(unmatched_all)
        for cand_text, cand_note in candidates:
            if cand_text == working:
                continue
            next_diag = parse_python_ast_diagnostic(clean_path, cand_text)
            if next_diag is None:
                notes.append(cand_note)
                return cand_text, True, notes
            next_line = int(next_diag.get("line") or 0)
            stk_after, unm_after = _scan_python_delimiters(cand_text)
            after_imbalance = len(stk_after) + len(unm_after)
            if next_line > lineno or (next_line == lineno and after_imbalance < before_imbalance):
                working = cand_text
                notes.append(cand_note)
                applied_step = True
                break

        if not applied_step:
            break

    final_ok = parse_python_ast_diagnostic(clean_path, working) is None
    return (working if final_ok else content), final_ok, (notes if final_ok else [])


def validate_file_content(path: str, content: str) -> tuple[bool, str, list[str]]:
    """Validate file content based on file extension and path.

    Returns:
        (is_valid, validation_status, issues_list)
        validation_status is one of:
          - "passed": Validated and parsed cleanly
          - "syntax_error": Syntax or structural parsing failed
          - "unsupported_toolchain": Language validator unavailable, reported accurately
          - "empty_file": File is unexpectedly empty
    """
    clean_path = path.replace("\\", "/").strip()
    suffix = Path(clean_path).suffix.lower()
    name = Path(clean_path).name.lower()

    # Database, binary, image, font, and runtime artifact files are not source code to validate
    if suffix in {".db", ".sqlite", ".sqlite3", ".log", ".pid", ".lock", ".ico", ".png", ".jpg", ".jpeg", ".svg", ".woff", ".woff2", ".ttf", ".eot"}:
        return True, "passed", []

    if not content or not content.strip():
        # Empty files are acceptable only for __init__.py or .gitkeep
        if name in {"__init__.py", ".gitkeep"}:
            return True, "passed", []
        return False, "syntax_error", [f"{path}: generated file is empty"]

    # 1. Python Validation (.py)
    if suffix == ".py":
        try:
            ast.parse(content, filename=clean_path)
            return True, "passed", []
        except SyntaxError as exc:
            msg = f"{clean_path}: Python syntax error at line {exc.lineno}: {exc.msg}"
            return False, "syntax_error", [msg]
        except Exception as exc:
            return False, "syntax_error", [f"{clean_path}: Python parse error: {exc}"]

    # 2. JSON Validation (.json)
    if suffix == ".json":
        try:
            parsed = json.loads(content)
            # Manifest check if package.json
            if name == "package.json":
                if not isinstance(parsed, dict):
                    return False, "syntax_error", [f"{clean_path}: package.json must be a JSON object"]
            return True, "passed", []
        except json.JSONDecodeError as exc:
            msg = f"{clean_path}: JSON syntax error at line {exc.lineno}, col {exc.colno}: {exc.msg}"
            return False, "syntax_error", [msg]

    # 3. YAML Validation (.yaml, .yml)
    if suffix in {".yaml", ".yml"}:
        if yaml is not None:
            try:
                yaml.safe_load(content)
                return True, "passed", []
            except Exception as exc:
                return False, "syntax_error", [f"{clean_path}: YAML syntax error: {exc}"]
        # Fallback: check basic balanced brackets/structure
        bracket_errors = _validate_balanced_brackets(content, lang="yaml")
        if bracket_errors:
            return False, "syntax_error", [f"{clean_path}: {err}" for err in bracket_errors[:3]]
        return True, "passed", []

    # 4. HTML Validation (.html, .htm)
    if suffix in {".html", ".htm"}:
        parser = _HTMLValidator()
        try:
            parser.feed(content)
            # Basic sanity check: content should have at least some markup
            if "<" not in content or ">" not in content:
                return False, "syntax_error", [f"{clean_path}: HTML file contains no HTML tags"]
            # Reject severe unclosed tag issues if present
            if len(parser.errors) > 5:
                return False, "syntax_error", [f"{clean_path}: {err}" for err in parser.errors[:3]]
            return True, "passed", []
        except Exception as exc:
            return False, "syntax_error", [f"{clean_path}: HTML parse error: {exc}"]

    # 5. CSS Validation (.css)
    if suffix == ".css":
        bracket_errors = _validate_balanced_brackets(content, lang="css")
        if bracket_errors:
            return False, "syntax_error", [f"{clean_path}: CSS syntax error: {bracket_errors[0]}"]
        return True, "passed", []

    # 6. JavaScript & TypeScript Validation (.js, .jsx, .ts, .tsx)
    if suffix in {".js", ".jsx", ".ts", ".tsx"}:
        # Use authoritative Node.js syntax checker when available for pure .js files
        if suffix == ".js":
            try:
                import subprocess
                res = subprocess.run(
                    ["node", "--check", "-"],
                    input=content,
                    text=True,
                    capture_output=True,
                    timeout=5,
                )
                if res.returncode == 0:
                    return True, "passed", []
                else:
                    first_err = [l.strip() for l in (res.stderr or "").splitlines() if l.strip()]
                    err_msg = first_err[-1] if first_err else "JavaScript syntax error"
                    return False, "syntax_error", [f"{clean_path}: {err_msg}"]
            except Exception:
                pass

        bracket_errors = _validate_balanced_brackets(content, lang="javascript")
        if bracket_errors:
            return False, "syntax_error", [f"{clean_path}: JavaScript/TypeScript syntax error: {bracket_errors[0]}"]
        # Check for truncated export/import statements
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        if lines:
            last_line = lines[-1]
            if last_line.startswith(("import ", "export ", "from ")) and not last_line.endswith((";", "}", ")", '"', "'", "`")):
                return False, "syntax_error", [f"{clean_path}: truncated trailing statement: {last_line[:60]}"]
        return True, "passed", []

    # 7. TOML Validation (.toml, pyproject.toml)
    if suffix == ".toml":
        if tomllib is not None:
            try:
                tomllib.loads(content)
                return True, "passed", []
            except Exception as exc:
                return False, "syntax_error", [f"{clean_path}: TOML syntax error: {exc}"]
        return True, "unsupported_toolchain", [f"TOML parser unavailable for {clean_path}"]

    # 8. Python Requirements (requirements.txt)
    if name in {"requirements.txt", "requirements-dev.txt"}:
        issues: list[str] = []
        for line_no, raw_line in enumerate(content.splitlines(), 1):
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            # Basic validation: lines shouldn't be natural language or markdown
            if line.startswith("```") or line.endswith("```"):
                issues.append(f"Line {line_no}: unexpected markdown code block delimiter in requirements.txt")
            elif any(token in line.lower() for token in ("here are", "dependencies:", "install with", "pip install")):
                issues.append(f"Line {line_no}: prose or shell command found in requirements.txt")
        if issues:
            return False, "syntax_error", [f"{clean_path}: {issues[0]}"]
        return True, "passed", []

    # Default: Allow text / markdown files (.md, .txt, etc.)
    return True, "passed", []
