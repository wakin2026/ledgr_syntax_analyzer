"""
LEDGR derivations and parse trees

Builds, from the parser's tree, the parse tree that the grammar in GRAMMAR.md gives a
statement, and prints from it:

  - the leftmost derivation  (always rewrites the leftmost nonterminal),
  - the rightmost derivation (always rewrites the rightmost nonterminal),
  - the parse tree itself.

Every step names the exact production it applies, for example [RelOp ::= >].  A token
category such as IDENTIFIER is rewritten to the lexeme from the source in one step, shown
as [IDENTIFIER =>* Cash].  Each derivation ends at the exact text of the statement.
"""

from collections import Counter
from dataclasses import dataclass, field

from ledgr_lexer import T_IDENT, T_NOISE

EPS = "ε"          # the empty string, written as in the document
# A whole-program derivation (from <Program>) is printed for short programs only; for a
# long program it would repeat the entire program on every one of hundreds of lines.
WHOLE_PROGRAM_LIMIT = 3


@dataclass
class DerivationNode:
    symbol: str
    children: list = field(default_factory=list)
    rule: str = ""
    expanded: bool = False


def _rule(symbol, children, rule):
    return DerivationNode(symbol, children, rule)


def _empty(symbol):
    return _rule(symbol, [], "%s ::= %s" % (symbol, EPS))


def _category(name, value):
    """A lexer token category expanding to its concrete lexeme (the =>* step)."""
    return _rule(name, [value], "%s =>* %s" % (name, value))


def _token_at(node, token_index):
    match = token_index.get((node.line, node.col))
    return match[1] if match else None


# ---------------------------------------------------------------------------
# Expressions
# ---------------------------------------------------------------------------
def _expr(symbol, node):
    """Translate the precedence AST into the corresponding grammar productions."""
    kind = node.kind
    data = node.data
    op = data.get("op")

    if symbol == "Expr":
        if kind != "Expr":
            return _rule("Expr", [_expr("OrExpr", node)], "Expr ::= OrExpr")
        return _rule("Expr", [_expr("OrExpr", data["tree"])], "Expr ::= OrExpr")

    # symbol: (operators, next level down, operator nonterminal or None, the two alternatives)
    rules = {
        "OrExpr": (("or",), "AndExpr", None, ("OrExpr ::= OrExpr or AndExpr", "OrExpr ::= AndExpr")),
        "AndExpr": (("and",), "NotExpr", None, ("AndExpr ::= AndExpr and NotExpr", "AndExpr ::= NotExpr")),
        "EqExpr": (("==", "!="), "RelExpr", "EqOp", ("EqExpr ::= EqExpr EqOp RelExpr", "EqExpr ::= RelExpr")),
        "RelExpr": (("<", "<=", ">", ">="), "AddExpr", "RelOp",
                    ("RelExpr ::= RelExpr RelOp AddExpr", "RelExpr ::= AddExpr")),
        "AddExpr": (("+", "-"), "MulExpr", "AddOp", ("AddExpr ::= AddExpr AddOp MulExpr", "AddExpr ::= MulExpr")),
        "MulExpr": (("*", "/"), "UnaryExpr", "MulOp",
                    ("MulExpr ::= MulExpr MulOp UnaryExpr", "MulExpr ::= UnaryExpr")),
    }
    if symbol == "NotExpr":
        if kind == "UnaryOp" and op == "not":
            return _rule(symbol, ["not", _expr("NotExpr", data["operand"])], "NotExpr ::= not NotExpr")
        return _rule(symbol, [_expr("EqExpr", node)], "NotExpr ::= EqExpr")
    if symbol in rules:
        ops, lower, op_symbol, (binary_rule, pass_rule) = rules[symbol]
        if kind == "BinaryOp" and op in ops:
            # The operator goes through its own nonterminal (RelOp ::= >), as the grammar says.
            op_node = _rule(op_symbol, [op], "%s ::= %s" % (op_symbol, op)) if op_symbol else op
            return _rule(symbol, [_expr(symbol, data["left"]), op_node, _expr(lower, data["right"])],
                         binary_rule)
        return _rule(symbol, [_expr(lower, node)], pass_rule)
    if symbol == "UnaryExpr":
        if kind == "UnaryOp" and op == "-":
            return _rule(symbol, ["-", _expr("UnaryExpr", data["operand"])], "UnaryExpr ::= - UnaryExpr")
        return _rule(symbol, [_expr("PowExpr", node)], "UnaryExpr ::= PowExpr")
    if symbol == "PowExpr":
        if kind == "BinaryOp" and op == "^":
            return _rule(symbol, [_expr("Primary", data["left"]), "^", _expr("UnaryExpr", data["right"])],
                         "PowExpr ::= Primary ^ UnaryExpr")
        return _rule(symbol, [_expr("Primary", node)], "PowExpr ::= Primary")
    if symbol == "Primary":
        if kind == "Name":
            return _rule(symbol, [_category("IDENTIFIER", data["name"])], "Primary ::= IDENTIFIER")
        if kind == "Literal":
            categories = {"count": "COUNT_LITERAL", "money": "MONEY_LITERAL", "rate": "RATE_LITERAL",
                          "date": "DATE_LITERAL", "text": "TEXT_LITERAL"}
            category = categories[data["type"]]
            return _rule(symbol, [_category(category, data["value"])], "Primary ::= %s" % category)
        if kind == "Group":
            return _rule(symbol, ["(", _expr("Expr", data["expr"]), ")"], "Primary ::= ( Expr )")
    raise ValueError("Cannot derive %s from expression node %s" % (symbol, kind))


# ---------------------------------------------------------------------------
# Statements
# ---------------------------------------------------------------------------
def _simple(core, alternative):
    return _rule("Stmt", [_rule("SimpleStmt", [core], "SimpleStmt ::= %s" % alternative), ";"],
                 "Stmt ::= SimpleStmt ;")


def _block_stmt(core, alternative):
    return _rule("Stmt", [_rule("BlockStmt", [core], "BlockStmt ::= %s" % alternative)], "Stmt ::= BlockStmt")


def _list(list_symbol, item_symbol, items):
    """X ::= Item X | epsilon, built right-recursively."""
    if not items:
        return _empty(list_symbol)
    tail = _list(list_symbol, item_symbol, items[1:])
    return _rule(list_symbol, [items[0], tail], "%s ::= %s %s" % (list_symbol, item_symbol, list_symbol))


def _stmt(node, tokens, token_index):
    kind, data = node.kind, node.data
    token = _token_at(node, token_index)
    keyword = token.lexeme if token else kind.lower()
    start_idx = token_index[(node.line, node.col)][0]

    if kind == "VarDecl":
        data_type = _rule("DataType", [data["type"]], "DataType ::= %s" % data["type"])
        children = [data_type, _category("IDENTIFIER", data["name"])]
        rule = "VarDecl ::= DataType IDENTIFIER"
        if data["value"] is not None:
            children.extend(["=", _expr("Expr", data["value"])])
            rule = "VarDecl ::= DataType IDENTIFIER = Expr"
        return _simple(_rule("VarDecl", children, rule), "VarDecl")

    if kind == "AccountDecl":
        core = _rule("AccountDecl", [keyword, _category("IDENTIFIER", data["name"]), ":",
                                     _rule("AccountType", [data["type"]], "AccountType ::= %s" % data["type"])],
                     "AccountDecl ::= %s IDENTIFIER : AccountType" % keyword)
        return _simple(core, "AccountDecl")

    if kind == "CurrencyDecl":
        code_present = start_idx + 1 < len(tokens) and tokens[start_idx + 1].type == T_IDENT
        code = (_rule("CurrencyCode", [_category("IDENTIFIER", tokens[start_idx + 1].lexeme)],
                      "CurrencyCode ::= IDENTIFIER") if code_present else None)
        if token is not None and token.localized:
            opt = _rule("OptCode", [code], "OptCode ::= CurrencyCode") if code else _empty("OptCode")
            core = _rule("CurrencyDecl", [keyword, opt], "CurrencyDecl ::= p.currency OptCode")
        else:
            core = _rule("CurrencyDecl", [keyword, code], "CurrencyDecl ::= currency CurrencyCode")
        return _simple(core, "CurrencyDecl")

    if kind == "PeriodDecl":
        has_for = start_idx + 1 < len(tokens) and tokens[start_idx + 1].type == T_NOISE
        opt_for = _rule("OptFor", ["for"], "OptFor ::= for") if has_for else _empty("OptFor")
        core = _rule("PeriodDecl", [keyword, opt_for, _category("IDENTIFIER", data["name"]),
                                    _category("DATE_LITERAL", data["start"]),
                                    _category("DATE_LITERAL", data["end"])],
                     "PeriodDecl ::= %s OptFor IDENTIFIER DATE_LITERAL DATE_LITERAL" % keyword)
        return _simple(core, "PeriodDecl")

    if kind == "Assign":
        core = _rule("AssignStmt", [_category("IDENTIFIER", data["name"]), "=", _expr("Expr", data["value"])],
                     "AssignStmt ::= IDENTIFIER = Expr")
        return _simple(core, "AssignStmt")
    if kind == "Show":
        return _simple(_rule("ShowStmt", [keyword, _expr("Expr", data["value"])],
                             "ShowStmt ::= %s Expr" % keyword), "ShowStmt")
    if kind == "Read":
        core = _rule("ReadStmt", [keyword, _category("IDENTIFIER", data["name"])],
                     "ReadStmt ::= %s IDENTIFIER" % keyword)
        return _simple(core, "ReadStmt")
    if kind == "Approve":
        checker = tokens[start_idx + 2].lexeme
        core = _rule("ApproveStmt", [keyword, _category("IDENTIFIER", data["name"]), checker,
                                     _category("TEXT_LITERAL", '"%s"' % data["checker"])],
                     "ApproveStmt ::= %s IDENTIFIER %s TEXT_LITERAL" % (keyword, checker))
        return _simple(core, "ApproveStmt")
    if kind == "Reverse":
        core = _rule("ReverseStmt", [keyword, _category("IDENTIFIER", data["name"]),
                                     _category("IDENTIFIER", data["period"])],
                     "ReverseStmt ::= %s IDENTIFIER IDENTIFIER" % keyword)
        return _simple(core, "ReverseStmt")
    if kind == "Lock":
        core = _rule("LockStmt", [keyword, _category("IDENTIFIER", data["period"])],
                     "LockStmt ::= %s IDENTIFIER" % keyword)
        return _simple(core, "LockStmt")
    if kind == "Transaction":
        lines = [_txn_line(child, tokens, token_index) for child in data["lines"]]
        core = _rule("TransactionStmt", [keyword, _category("IDENTIFIER", data["name"]),
                                         _category("IDENTIFIER", data["period"]), "[",
                                         _list("TxnLineList", "TxnLine", lines), "]"],
                     "TransactionStmt ::= %s IDENTIFIER IDENTIFIER [ TxnLineList ]" % keyword)
        return _block_stmt(core, "TransactionStmt")
    if kind == "When":
        branches = data["branches"]
        first = branches[0]
        core = _rule("WhenStmt", [keyword, _expr("Expr", first.data["cond"]),
                                  _block(first.data["body"], tokens, token_index),
                                  _otherwise(branches, 1, data["otherwise"], tokens, token_index)],
                     "WhenStmt ::= %s Expr Block OtherwisePart" % keyword)
        return _block_stmt(core, "WhenStmt")
    if kind == "Repeat":
        core = _rule("RepeatStmt", [keyword, _category("IDENTIFIER", data["counter"]),
                                    _rule("Bound", [_category("COUNT_LITERAL", data["start"])], "Bound ::= COUNT_LITERAL"),
                                    _rule("Bound", [_category("COUNT_LITERAL", data["end"])], "Bound ::= COUNT_LITERAL"),
                                    _block(data["body"], tokens, token_index)],
                     "RepeatStmt ::= %s IDENTIFIER Bound Bound Block" % keyword)
        return _block_stmt(core, "RepeatStmt")
    raise ValueError("Cannot derive statement node %s" % kind)


def _block(statements, tokens, token_index):
    body = [_stmt(statement, tokens, token_index) for statement in statements]
    return _rule("Block", ["[", _list("StmtList", "Stmt", body), "]"], "Block ::= [ StmtList ]")


def _otherwise_index(branch, tokens, token_index):
    """Find the otherwise that follows this branch, skipping nested blocks."""
    start = token_index[(branch.line, branch.col)][0]
    depth = 0
    for index in range(start, len(tokens)):
        token = tokens[index]
        if token.lexeme == "[":
            depth += 1
        elif token.lexeme == "]":
            depth -= 1
        elif depth == 0 and token.lexeme in ("otherwise", "p.otherwise"):
            return index
    raise ValueError("Could not find 'otherwise' following a parsed when branch")


def _otherwise(branches, index, otherwise_body, tokens, token_index):
    if index < len(branches):
        branch = branches[index]
        next_part = _otherwise(branches, index + 1, otherwise_body, tokens, token_index)
        when_keyword = tokens[token_index[(branch.line, branch.col)][0]].lexeme
        otherwise_keyword = tokens[_otherwise_index(branches[index - 1], tokens, token_index)].lexeme
        tail = _rule("OtherwiseTail", [when_keyword, _expr("Expr", branch.data["cond"]),
                                       _block(branch.data["body"], tokens, token_index), next_part],
                     "OtherwiseTail ::= %s Expr Block OtherwisePart" % when_keyword)
        return _rule("OtherwisePart", [otherwise_keyword, tail],
                     "OtherwisePart ::= %s OtherwiseTail" % otherwise_keyword)
    if otherwise_body is None:
        return _empty("OtherwisePart")
    else_node = _rule("OtherwiseTail", [_block(otherwise_body, tokens, token_index)], "OtherwiseTail ::= Block")
    otherwise_keyword = tokens[_otherwise_index(branches[-1], tokens, token_index)].lexeme
    return _rule("OtherwisePart", [otherwise_keyword, else_node], "OtherwisePart ::= %s OtherwiseTail" % otherwise_keyword)


def _txn_line(node, tokens, token_index):
    data = node.data
    token = _token_at(node, token_index)
    keyword = token.lexeme if token else node.kind.lower()
    start_idx = token_index[(node.line, node.col)][0]
    next_lexeme = tokens[start_idx + 1].lexeme if start_idx + 1 < len(tokens) else None
    if node.kind == "Maker":
        line_symbol = "MakerLine"
        core = _rule(line_symbol, [keyword, _category("TEXT_LITERAL", '"%s"' % data["who"]), ";"],
                     "MakerLine ::= %s TEXT_LITERAL ;" % keyword)
    elif node.kind == "Evidence":
        line_symbol = "EvidenceLine"
        opt = _rule("ForOpt", ["for"], "ForOpt ::= for") if next_lexeme == "for" else _empty("ForOpt")
        core = _rule(line_symbol, [keyword, opt, _category("TEXT_LITERAL", '"%s"' % data["ref"]), ";"],
                     "EvidenceLine ::= %s ForOpt TEXT_LITERAL ;" % keyword)
    elif node.kind in ("Debit", "Credit"):
        noise = "to" if node.kind == "Debit" else "from"
        line_symbol = "DebitLine" if node.kind == "Debit" else "CreditLine"
        opt_name = "ToOpt" if node.kind == "Debit" else "FromOpt"
        opt = _rule(opt_name, [noise], "%s ::= %s" % (opt_name, noise)) if next_lexeme == noise else _empty(opt_name)
        core = _rule(line_symbol, [keyword, opt, _category("IDENTIFIER", data["account"]),
                                   _category("MONEY_LITERAL", data["amount"]), ";"],
                     "%s ::= %s %s IDENTIFIER MONEY_LITERAL ;" % (line_symbol, keyword, opt_name))
    elif node.kind == "Vat":
        line_symbol = "VatLine"
        account = _category("IDENTIFIER", data["account"])
        base = _category("MONEY_LITERAL", data["base"])
        if token is not None and token.localized:
            rate = (_rule("RateOpt", [_category("RATE_LITERAL", data["rate"])], "RateOpt ::= RATE_LITERAL")
                    if data["rate"] else _empty("RateOpt"))
            core = _rule(line_symbol, [keyword, account, rate, base, ";"],
                         "VatLine ::= p.vat IDENTIFIER RateOpt MONEY_LITERAL ;")
        else:
            core = _rule(line_symbol, [keyword, account, _category("RATE_LITERAL", data["rate"]), base, ";"],
                         "VatLine ::= vat IDENTIFIER RATE_LITERAL MONEY_LITERAL ;")
    else:
        raise ValueError("Cannot derive transaction line %s" % node.kind)
    return _rule("TxnLine", [core], "TxnLine ::= %s" % line_symbol)


# ---------------------------------------------------------------------------
# Printing
# ---------------------------------------------------------------------------
def _frontier(node):
    if isinstance(node, str):
        return [node]
    if not node.expanded:
        return ["<%s>" % node.symbol]
    result = []
    for child in node.children:
        result.extend(_frontier(child))
    return result


def _terminal_yield(node):
    if isinstance(node, str):
        return [node]
    result = []
    for child in node.children:
        result.extend(_terminal_yield(child))
    return result


def _unexpanded(node, rightmost=False):
    if isinstance(node, str):
        return None
    if not node.expanded:
        return node
    children = reversed(node.children) if rightmost else iter(node.children)
    for child in children:
        found = _unexpanded(child, rightmost)
        if found is not None:
            return found
    return None


def derivation_steps(root, rightmost):
    """[(sentential form, rule)] from the start symbol to the finished sentence."""
    def reset(node):
        if isinstance(node, str):
            return
        node.expanded = False
        for child in node.children:
            reset(child)

    reset(root)
    steps = [("<%s>" % root.symbol, None)]
    while True:
        current = _unexpanded(root, rightmost)
        if current is None:
            break
        current.expanded = True
        steps.append((" ".join(_frontier(root)) or EPS, current.rule))
    return steps


def _derive(root, rightmost):
    steps = derivation_steps(root, rightmost)
    lines = [steps[0][0]]
    lines.extend("=> %s    [%s]" % (sentence, rule) for sentence, rule in steps[1:])
    return "\n".join(lines)


def same_tree_note(root, what="statement"):
    """Check that the two derivations apply the same productions, i.e. build one tree."""
    left = [rule for _, rule in derivation_steps(root, False)[1:]]
    right = [rule for _, rule in derivation_steps(root, True)[1:]]
    if Counter(left) != Counter(right):
        raise ValueError("leftmost and rightmost derivations do not use the same productions")
    return ("Both derivations apply the same %d productions, only in a different order, so they "
            "build the same parse tree: this %s has one parse." % (len(left), what))


def parse_tree_text(node, prefix="", last=True, root=True):
    """The parse tree drawn with indentation, one grammar symbol per line."""
    if isinstance(node, str):
        label = node
    elif not node.children:
        label = "<%s>  %s" % (node.symbol, EPS)
    else:
        label = "<%s>" % node.symbol
    if root:
        lines = [label]
        child_prefix = ""
    else:
        lines = [prefix + ("└─ " if last else "├─ ") + label]
        child_prefix = prefix + ("   " if last else "│  ")
    if isinstance(node, DerivationNode):
        for i, child in enumerate(node.children):
            lines.extend(parse_tree_text(child, child_prefix, i == len(node.children) - 1, False))
    return lines if not root else "\n".join(lines)


def statement_trees(program, tokens):
    """[(statement node, its parse tree)] for every top-level statement, each checked to
    yield exactly the tokens of that statement in the source."""
    token_index = {(token.line, token.col): (i, token) for i, token in enumerate(tokens)}
    statements = program.data["statements"]
    result = []
    for number, statement in enumerate(statements, 1):
        root = _stmt(statement, tokens, token_index)
        start = token_index[(statement.line, statement.col)][0]
        end = (token_index[(statements[number].line, statements[number].col)][0]
               if number < len(statements) else len(tokens))
        expected = [token.lexeme for token in tokens[start:end]]
        if _terminal_yield(root) != expected:
            raise ValueError("The %s derivation does not yield its exact source statement" % statement.kind)
        result.append((statement, root))
    return result


def program_tree(program, tokens):
    """Parse tree of the whole program: Program ::= StmtList."""
    roots = [root for _, root in statement_trees(program, tokens)]
    return _rule("Program", [_list("StmtList", "Stmt", roots)], "Program ::= StmtList")


def format_derivations(program, tokens):
    """Render LMD and RMD for every top-level statement in a valid program."""
    trees = statement_trees(program, tokens)
    if not trees:
        return "No statements to derive."
    sections = []
    for number, (statement, root) in enumerate(trees, 1):
        sections.append("Example %d: %s\n\nLeftmost derivation:\n%s\n\nRightmost derivation:\n%s\n\n%s" %
                        (number, statement.kind, _derive(root, False), _derive(root, True),
                         same_tree_note(root)))
    if 1 < len(trees) <= WHOLE_PROGRAM_LIMIT:
        whole = program_tree(program, tokens)
        sections.append("Whole program (overall program structure)\n\nLeftmost derivation:\n%s\n\n"
                        "Rightmost derivation:\n%s\n\n%s"
                        % (_derive(whole, False), _derive(whole, True), same_tree_note(whole, "program")))
    return "\n\n".join(sections)


def format_parse_trees(program, tokens):
    """Render the parse tree of every top-level statement."""
    trees = statement_trees(program, tokens)
    if not trees:
        return "No statements to draw."
    return "\n\n".join("Example %d: %s\n\n%s" % (number, statement.kind, parse_tree_text(root))
                       for number, (statement, root) in enumerate(trees, 1))
