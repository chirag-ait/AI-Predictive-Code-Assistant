"""
Predictive Code Assistant - project-aware hybrid analysis engine.

Uses Python AST, safe text-pattern checks, 8-line text batches, developer-intent
relevance, cross-file identifier context, and an optional ML severity classifier
supplied by ml_risk_model.py. Uploaded source code is never imported or executed.
The ML component classifies severity for detected findings; it is not a standalone
bug detector and its confidence is not a calibrated bug probability.
"""

import ast
import re


def _finding(
    category,
    severity,
    title,
    description,
    file_path,
    line,
    evidence,
    recommendation,
    confidence=0.85,
):
    return {
        "category": category,
        "severity": severity,
        "title": title,
        "description": description,
        "file_path": file_path,
        "line_number": line,
        "evidence": evidence,
        "recommendation": recommendation,
        "confidence": confidence,
        "is_verified": False,
    }


def _python_findings(source, file_path):
    findings = []

    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [
            _finding(
                "Correctness",
                "High",
                "Python syntax error",
                f"Python could not parse this file: {exc.msg}.",
                file_path,
                exc.lineno or 1,
                exc.text or "",
                "Correct the syntax error and run the project's tests.",
                0.99,
            )
        ]

    parents = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = ""
            if isinstance(node.func, ast.Name):
                name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                name = node.func.attr

            if name in {"eval", "exec"}:
                findings.append(
                    _finding(
                        "Security",
                        "High",
                        "Dynamic code execution",
                        f"{name}() executes dynamically supplied code and may allow code injection.",
                        file_path,
                        node.lineno,
                        name,
                        "Avoid eval() and exec(). Use explicit parsing or controlled alternatives.",
                        0.96,
                    )
                )

            if name == "loads" and isinstance(node.func, ast.Attribute):
                if node.func.value.id if isinstance(node.func.value, ast.Name) else False:
                    if node.func.value.id == "pickle":
                        findings.append(
                            _finding(
                                "Security",
                                "High",
                                "Unsafe pickle deserialization",
                                "pickle.loads() can execute attacker-controlled code when loading untrusted data.",
                                file_path,
                                node.lineno,
                                "pickle.loads(...)",
                                "Do not deserialize untrusted data with pickle. Use a safe data format such as JSON.",
                                0.97,
                            )
                        )

            if name in {"get", "post", "put", "patch", "delete", "request"}:
                if isinstance(node.func, ast.Attribute):
                    owner = node.func.value
                    is_requests = (
                        isinstance(owner, ast.Name) and owner.id == "requests"
                    )
                    has_timeout = any(
                        keyword.arg == "timeout" for keyword in node.keywords
                    )
                    if is_requests and not has_timeout:
                        findings.append(
                            _finding(
                                "Reliability",
                                "Medium",
                                "HTTP request has no timeout",
                                "This request may wait indefinitely if the remote server does not respond.",
                                file_path,
                                node.lineno,
                                "requests call without timeout=",
                                "Set a reasonable timeout and handle timeout exceptions.",
                                0.92,
                            )
                        )

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for default in node.args.defaults:
                if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                    findings.append(
                        _finding(
                            "Correctness",
                            "Medium",
                            "Mutable default function argument",
                            f"Function '{node.name}' uses a mutable object as a default argument. The object may be shared across calls.",
                            file_path,
                            node.lineno,
                            f"Function: {node.name}",
                            "Use None as the default and create a new list, dictionary, or set inside the function.",
                            0.94,
                        )
                    )
                    break

        if isinstance(node, ast.ExceptHandler):
            if node.type is None:
                findings.append(
                    _finding(
                        "Reliability",
                        "Medium",
                        "Bare exception handler",
                        "A bare except catches almost every exception, including exceptions that should usually propagate.",
                        file_path,
                        node.lineno,
                        "except:",
                        "Catch specific exception types and handle them deliberately.",
                        0.90,
                    )
                )

            if node.type is not None and len(node.body) == 1:
                only_statement = node.body[0]
                if isinstance(only_statement, ast.Pass):
                    findings.append(
                        _finding(
                            "Reliability",
                            "Medium",
                            "Exception silently ignored",
                            "An exception is caught and ignored, which can hide failures and make debugging difficult.",
                            file_path,
                            node.lineno,
                            "except ...: pass",
                            "Log the exception or handle the failure explicitly.",
                            0.91,
                        )
                    )

    # Detect computationally nested loops, but ignore interactive menu loops
    # such as `while True: input(...); if choice == ...: for item in ...`.
    def contains_input_call(loop_node):
        return any(
            isinstance(child, ast.Call)
            and isinstance(child.func, ast.Name)
            and child.func.id == "input"
            for child in ast.walk(loop_node)
        )

    def contains_break(loop_node):
        return any(isinstance(child, ast.Break) for child in ast.walk(loop_node))

    def nested_loops_without_functions(loop_node):
        """Yield nested loops, excluding loops inside nested functions/classes."""
        stack = list(loop_node.body)
        while stack:
            child = stack.pop()
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
                continue
            if isinstance(child, (ast.For, ast.AsyncFor, ast.While)):
                yield child
                continue
            stack.extend(ast.iter_child_nodes(child))

    for node in ast.walk(tree):
        if not isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
            continue
        is_interactive_menu = (
            isinstance(node, ast.While)
            and isinstance(node.test, ast.Constant)
            and node.test.value is True
            and contains_input_call(node)
            and contains_break(node)
        )
        if is_interactive_menu:
            continue

        nested = next(nested_loops_without_functions(node), None)
        if nested is not None:
            findings.append(
                _finding(
                    "Performance",
                    "Medium",
                    "Nested data-processing loop",
                    "A loop contains another loop in its execution body. If both iterate over growing collections, runtime may grow multiplicatively. This is a review warning, not proof of a performance defect.",
                    file_path,
                    nested.lineno,
                    "Nested loop structure",
                    "Check the actual collection sizes and consider a dictionary, set, indexed lookup, or database-side operation if the inner loop repeatedly searches data.",
                    0.78,
                )
            )

    # A sqlite3.Connection context manager commits/rolls back transactions,
    # but it does not close the connection. Detect this when a project helper
    # returns sqlite3.connect(...) and callers use `with self._connect()`.
    connect_helper_returns_sqlite = False
    for candidate in ast.walk(tree):
        if isinstance(candidate, (ast.FunctionDef, ast.AsyncFunctionDef)) and candidate.name == "_connect":
            for returned in ast.walk(candidate):
                if isinstance(returned, ast.Return) and isinstance(returned.value, ast.Call):
                    func = returned.value.func
                    if (
                        isinstance(func, ast.Attribute)
                        and func.attr == "connect"
                        and isinstance(func.value, ast.Name)
                        and func.value.id == "sqlite3"
                    ):
                        connect_helper_returns_sqlite = True
                        break
            if not connect_helper_returns_sqlite:
                assigned_sqlite_connection = any(
                    isinstance(statement, ast.Assign)
                    and isinstance(statement.value, ast.Call)
                    and isinstance(statement.value.func, ast.Attribute)
                    and statement.value.func.attr == "connect"
                    and isinstance(statement.value.func.value, ast.Name)
                    and statement.value.func.value.id == "sqlite3"
                    for statement in ast.walk(candidate)
                )
                returns_connection_name = any(
                    isinstance(statement, ast.Return)
                    and isinstance(statement.value, ast.Name)
                    and statement.value.id == "connection"
                    for statement in ast.walk(candidate)
                )
                connect_helper_returns_sqlite = assigned_sqlite_connection and returns_connection_name

    if connect_helper_returns_sqlite:
        for candidate in ast.walk(tree):
            if not isinstance(candidate, (ast.With, ast.AsyncWith)):
                continue
            for item in candidate.items:
                expression = item.context_expr
                if (
                    isinstance(expression, ast.Call)
                    and isinstance(expression.func, ast.Attribute)
                    and expression.func.attr == "_connect"
                ):
                    findings.append(
                        _finding(
                            "Reliability",
                            "Medium",
                            "SQLite connection may not be closed",
                            "The helper returns sqlite3.connect(...), but SQLite's connection context manager manages transaction commit/rollback; it does not automatically close the connection. Repeated repository operations can leave connections open until garbage collection.",
                            file_path,
                            candidate.lineno,
                            "with self._connect() as connection:",
                            "Close the connection explicitly. For example, use `with closing(self._connect()) as connection, connection:` from contextlib, or use try/finally and call connection.close().",
                            0.97,
                        )
                    )
                    break

    # Flag directly interpolated SQL passed to execute/executemany.
    for candidate in ast.walk(tree):
        if not isinstance(candidate, ast.Call) or not isinstance(candidate.func, ast.Attribute):
            continue
        if candidate.func.attr not in {"execute", "executemany"} or not candidate.args:
            continue
        query = candidate.args[0]
        is_dynamic_query = isinstance(query, (ast.JoinedStr, ast.BinOp))
        if isinstance(query, ast.Call) and isinstance(query.func, ast.Attribute):
            is_dynamic_query = is_dynamic_query or query.func.attr == "format"
        if is_dynamic_query:
            findings.append(
                _finding(
                    "Security",
                    "High",
                    "Potential SQL injection through dynamic query",
                    "A SQL execution call builds its query dynamically. If untrusted values are interpolated into SQL text, an attacker may alter the query.",
                    file_path,
                    candidate.lineno,
                    "Dynamic SQL passed to execute()",
                    "Use parameterized SQL placeholders and pass user-controlled values separately as the parameters argument.",
                    0.90,
                )
            )

    # Broad exception handlers can hide programming errors. Keep this low
    # severity because broad catches can be intentional at application edges.
    for candidate in ast.walk(tree):
        if isinstance(candidate, ast.ExceptHandler) and isinstance(candidate.type, ast.Name):
            if candidate.type.id == "Exception":
                findings.append(
                    _finding(
                        "Reliability",
                        "Low",
                        "Broad exception handler",
                        "Catching Exception can hide unexpected programming errors if the failure is only printed or ignored.",
                        file_path,
                        candidate.lineno,
                        "except Exception",
                        "Catch expected exception types where possible. Keep a broad handler only at a deliberate application boundary, and log enough context for debugging.",
                        0.76,
                    )
                )

    return findings


def _pattern_findings(source, file_path):
    findings = []

    patterns = [
        (
            r"\beval\s*\(",
            "Security",
            "High",
            "Dynamic code execution",
            "eval() executes dynamically supplied expressions and may create code-injection risks.",
            "Replace eval() with explicit parsing or a safe mapping of allowed operations.",
        ),
        (
            r"\bexec\s*\(",
            "Security",
            "High",
            "Dynamic code execution",
            "exec() executes dynamically supplied code and may create code-injection risks.",
            "Avoid exec() and use explicit, controlled program logic.",
        ),
        (
            r"\bshell\s*=\s*True",
            "Security",
            "High",
            "Shell command injection risk",
            "Passing untrusted input to a shell command may allow command injection.",
            "Avoid shell=True. Pass arguments as a list and validate all external input.",
        ),
        (
            r"(?i)(password|secret|api_key|token)\s*=\s*['\"][^'\"]{5,}['\"]",
            "Security",
            "High",
            "Possible hardcoded secret",
            "A credential or secret appears to be written directly in source code.",
            "Move secrets to environment variables or a secure secrets manager and rotate exposed credentials.",
        ),
        (
            r"(?i)\bSELECT\s+\*\s+FROM\b",
            "Scalability",
            "Low",
            "Broad database query",
            "SELECT * retrieves every column and may transfer unnecessary data.",
            "Select only the required columns. Add filtering and pagination where appropriate.",
        ),
        (
            r"\byaml\.load\s*\(",
            "Security",
            "High",
            "Potentially unsafe YAML loading",
            "yaml.load() may be unsafe when parsing untrusted YAML, depending on the loader.",
            "Use yaml.safe_load() for untrusted YAML input.",
        ),
        (
            r"\bdebug\s*=\s*True",
            "Security",
            "Medium",
            "Debug mode enabled",
            "Debug mode may expose internal information if enabled in production.",
            "Disable debug mode in production and configure it through environment-specific settings.",
        ),
    ]

    lines = source.splitlines()
    batch_size = 8

    # Scan in eight-line windows. Each finding retains its absolute file line.
    # AST checks still run once on the complete file so multi-line structures
    # and cross-line syntax are not broken at batch boundaries.
    for batch_start in range(0, len(lines), batch_size):
        batch = lines[batch_start:batch_start + batch_size]
        for offset, line in enumerate(batch):
            line_number = batch_start + offset + 1
            for pattern, category, severity, title, description, recommendation in patterns:
                if re.search(pattern, line):
                    findings.append(
                        _finding(
                            category,
                            severity,
                            title,
                            description,
                            file_path,
                            line_number,
                            line.strip()[:300],
                            recommendation,
                            0.88,
                        )
                    )

    return findings


def _intent_focus(intent):
    text = (intent or "").lower()

    focus_keywords = {
        "Security": [
            "security", "secure", "authentication", "authorization",
            "privacy", "protect", "attack", "injection", "encryption",
        ],
        "Scalability": [
            "scale", "scalability", "users", "traffic", "large",
            "growth", "concurrent", "capacity",
        ],
        "Performance": [
            "performance", "fast", "speed", "latency", "efficient",
            "optimise", "optimize", "response time",
        ],
        "Reliability": [
            "reliable", "reliability", "stable", "availability",
            "fault tolerant", "resilient", "error handling",
        ],
        "Correctness": [
            "correct", "accuracy", "data integrity", "consistent",
            "validation", "quality", "bug free",
        ],
        "Maintainability": [
            "maintain", "readable", "modular", "clean code",
            "extensible", "testable", "maintainability",
        ],
    }

    matched = []
    for category, keywords in focus_keywords.items():
        if any(keyword in text for keyword in keywords):
            matched.append(category)

    return matched


def _apply_intent_relevance(findings, intent):
    focus = _intent_focus(intent)

    for item in findings:
        category = item["category"]

        if not intent or not intent.strip():
            item["intent_relevance"] = "Not evaluated"
            item["intent_score"] = 0
            item["intent_reason"] = "No project intent was supplied."
            continue

        if category in focus:
            item["intent_relevance"] = "High"
            item["intent_score"] = 3
            item["intent_reason"] = (
                f"This finding directly relates to the project's stated "
                f"{category.lower()} objective."
            )
        elif category in {"Security", "Reliability", "Correctness"}:
            item["intent_relevance"] = "Medium"
            item["intent_score"] = 2
            item["intent_reason"] = (
                "This issue can affect overall project quality, even though "
                "it is not an exact match for the detected intent focus."
            )
        else:
            item["intent_relevance"] = "Low"
            item["intent_score"] = 1
            item["intent_reason"] = (
                "This finding is useful to review but has a weaker connection "
                "to the stated project intent."
            )

    return focus


def _risk_percentage(item, ml_prediction=None, related_files=None):
    """Create a transparent heuristic risk score, not a calibrated bug probability."""
    base = {"Critical": 96, "High": 82, "Medium": 62, "Low": 38}.get(
        str(item.get("severity", "Low")).title(), 38
    )
    intent_bonus = {"High": 5, "Medium": 2, "Low": 0}.get(
        str(item.get("intent_relevance", "Low")), 0
    )
    context_bonus = min(8, 2 * len(related_files or []))
    rule_confidence = max(0.0, min(1.0, float(item.get("confidence", 0.75))))
    score = float((0.78 * base) + (0.22 * rule_confidence * 100) + intent_bonus + context_bonus)

    if ml_prediction:
        ml_base = {
            "critical": 96, "high": 82, "medium": 62, "low": 38
        }.get(str(ml_prediction.get("predicted_severity", "")).lower(), base)
        ml_confidence = float(ml_prediction.get("confidence", 0))
        # Give the model modest influence only when its class confidence is useful.
        weight = 0.20 * min(1.0, max(0.0, (ml_confidence - 30.0) / 50.0))
        score = (1.0 - weight) * score + weight * ml_base

    score = max(1, min(99, round(score)))
    band = "Very high" if score >= 85 else "High" if score >= 70 else "Moderate" if score >= 45 else "Low"
    return score, band


def _related_project_files(item, project_context):
    if not project_context:
        return [], []

    symbol_files = project_context.get("symbol_files", {})
    file_symbols = project_context.get("file_symbols", {})
    tokens = set(file_symbols.get(item.get("file_path", ""), []))
    tokens.update(re.findall(r"\b[A-Za-z_][A-Za-z0-9_]{2,}\b", " ".join([
        str(item.get("evidence", "")),
        str(item.get("title", "")),
        str(item.get("description", "")),
    ])))
    ignored = {
        "this", "that", "with", "from", "line", "call", "code", "file",
        "true", "false", "none", "self", "return", "class", "function",
        "except", "error", "risk", "value", "string", "integer", "list",
    }
    tokens = {token for token in tokens if token.lower() not in ignored}
    current = item.get("file_path", "")
    related = set()
    matched_symbols = []
    for token in tokens:
        locations = symbol_files.get(token, [])
        others = [path for path in locations if path != current]
        if others:
            matched_symbols.append(token)
            related.update(others)
    return sorted(related)[:8], sorted(set(matched_symbols))[:8]


def _enrich_findings(findings, intent, project_context=None, ml_model=None):
    for item in findings:
        related_files, related_symbols = _related_project_files(item, project_context)
        item["related_files"] = related_files
        item["related_symbols"] = related_symbols
        item["project_context_matches"] = len(related_files)

        ml_prediction = None
        if ml_model is not None:
            ml_text = " ".join([
                str(item.get("title", "")),
                str(item.get("category", "")),
                str(item.get("description", "")),
                str(item.get("evidence", "")),
                str(item.get("recommendation", "")),
            ])
            try:
                probabilities = ml_model.predict_proba([ml_text[:12000]])[0]
                classes = list(ml_model.classes_)
                ranked = sorted(
                    [
                        {"severity": str(label), "score": round(float(prob) * 100, 1)}
                        for label, prob in zip(classes, probabilities)
                    ],
                    key=lambda entry: entry["score"],
                    reverse=True,
                )
                ml_prediction = {
                    "predicted_severity": ranked[0]["severity"],
                    "confidence": ranked[0]["score"],
                    "class_scores": ranked,
                    "model": "TF-IDF + Logistic Regression",
                }
            except Exception:
                ml_prediction = None

        if ml_prediction:
            item["ml_prediction"] = ml_prediction
            item["ml_severity"] = ml_prediction["predicted_severity"]
            item["ml_confidence"] = ml_prediction["confidence"]

        score, band = _risk_percentage(item, ml_prediction, related_files)
        item["risk_score"] = score
        item["risk_band"] = band
        item["risk_score_note"] = (
            "Heuristic risk score combining rule severity, rule confidence, "
            "developer-intent relevance, project-context matches and an optional ML severity estimate. "
            "It is not a calibrated probability of a bug."
        )

    return findings


def analyze_code(source, file_path="unknown.py", intent=None, project_context=None, ml_model=None):
    source = str(source or "")
    findings = []

    if file_path.lower().endswith(".py"):
        findings.extend(_python_findings(source, file_path))

    findings.extend(_pattern_findings(source, file_path))

    # Remove duplicate findings produced by AST and text-pattern checks.
    unique = {}
    for item in findings:
        key = (
            item["category"],
            item["title"],
            item["line_number"],
        )
        if key not in unique:
            unique[key] = item

    findings = list(unique.values())
    focus = _apply_intent_relevance(findings, intent)
    findings = _enrich_findings(findings, intent, project_context, ml_model)

    severity_order = {"High": 3, "Medium": 2, "Low": 1}

    findings.sort(
        key=lambda item: (
            -severity_order.get(item["severity"], 0),
            -item.get("risk_score", 0),
            -item.get("intent_score", 0),
            item["file_path"],
            item["line_number"],
        )
    )

    return {
        "file_path": file_path,
        "language": file_path.rsplit(".", 1)[-1].lower()
        if "." in file_path else "unknown",
        "total_findings": len(findings),
        "findings": findings,
        "engine": "hybrid-static-ml-project-aware-v4",
        "analysis_batch_size": 8,
        "analysis_batches": (len(source.splitlines()) + 7) // 8,
        "intent_context": {
            "provided": bool(intent and intent.strip()),
            "intent": intent or "",
            "focus_areas": focus,
        },
        "note": (
            "Hybrid static analysis with optional severity ML, 8-line text batches, "
            "developer-intent relevance and cross-file project context. Findings require "
            "developer review; uploaded code is not executed. Risk scores are heuristic, not calibrated probabilities."
        ),
    }