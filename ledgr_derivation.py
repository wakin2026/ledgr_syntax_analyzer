"""Build grammar-based leftmost and rightmost derivations from the parser tree."""

from dataclasses import dataclass, field

from ledgr_lexer import (
    T_DEC, T_DATE, T_IDENT, T_INT, T_RATE, T_TEXT, T_NOISE,
)
from ledgr_parser_statement import Node


@dataclass
class DerivationNode:
    symbol: str
    children: list = field(default_factory=list)
    rule: str = ""
    expanded: bool = False


def _rule(symbol, children, rule):
    return DerivationNode(symbol, children, rule)


def _category(name, value):
    """A lexer token category expanding to its concrete lexeme (the =>* step)."""
    return _rule(name, [value], "%s =>* %s" % (name, value))


def _token_at(node, token_index):
    match = token_index.get((node.line, node.col))
    return match[1] if match else None


def _expr(symbol, node):
    """Translate the precedence AST into the corresponding grammar productions."""
    kind = node.kind
    data = node.data
    op = data.get("op")

    if symbol == "Expr":
        if kind != "Expr":
            return _rule("Expr", [_expr("OrExpr", node)], "Expr ::= OrExpr")
        return _rule("Expr", [_expr("OrExpr", data["tree"])], "Expr ::= OrExpr")

    rules = {
        "OrExpr": ("or", "AndExpr", "OrExpr ::= OrExpr or AndExpr | AndExpr"),
        "AndExpr": ("and", "NotExpr", "AndExpr ::= AndExpr and NotExpr | NotExpr"),
        "EqExpr": (("==", "!="), "RelExpr", "EqExpr ::= EqExpr EqOp RelExpr | RelExpr"),
        "RelExpr": (("<", "<=", ">", ">="), "AddExpr", "RelExpr ::= RelExpr RelOp AddExpr | AddExpr"),
        "AddExpr": (("+", "-"), "MulExpr", "AddExpr ::= AddExpr AddOp MulExpr | MulExpr"),
        "MulExpr": (("*", "/"), "UnaryExpr", "MulExpr ::= MulExpr MulOp UnaryExpr | UnaryExpr"),
    }
    if symbol == "NotExpr":
        if kind == "UnaryOp" and op == "not":
            return _rule(symbol, ["not", _expr("NotExpr", data["operand"])], "NotExpr ::= not NotExpr")
        return _rule(symbol, [_expr("EqExpr", node)], "NotExpr ::= EqExpr")
    if symbol in rules:
        ops, lower, rule = rules[symbol]
        op_set = (ops,) if isinstance(ops, str) else ops
        if kind == "BinaryOp" and op in op_set:
            return _rule(symbol, [_expr(symbol, data["left"]), op, _expr(lower, data["right"])], rule)
        return _rule(symbol, [_expr(lower, node)], rule)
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


def _stmt(node, tokens, token_index):
    kind, data = node.kind, node.data
    token = _token_at(node, token_index)
    keyword = token.lexeme if token else kind.lower()

    if kind == "VarDecl":
        data_type = _rule("DataType", [data["type"]], "DataType ::= money | text | date | count")
        children = [data_type, _category("IDENTIFIER", data["name"])]
        rule = "VarDecl ::= DataType IDENTIFIER"
        if data["value"] is not None:
            children.extend(["=", _expr("Expr", data["value"])])
            rule = "VarDecl ::= DataType IDENTIFIER = Expr"
        core = _rule("VarDecl", children, rule)
        return _rule("Stmt", [_rule("SimpleStmt", [core], "SimpleStmt ::= VarDecl"), ";"], "Stmt ::= SimpleStmt ;")

    if kind == "AccountDecl":
        core = _rule("AccountDecl", [keyword, _category("IDENTIFIER", data["name"]), ":",
                                     _rule("AccountType", [data["type"]], "AccountType ::= %s" % data["type"])],
                     "AccountDecl ::= account IDENTIFIER : AccountType")
        return _simple(core, "AccountDecl")

    if kind == "CurrencyDecl":
        localized = bool(token and token.localized)
        start_idx = token_index[(node.line, node.col)][0]
        code_present = start_idx + 1 < len(tokens) and tokens[start_idx + 1].type == T_IDENT
        if localized:
            opt = (_rule("OptCode", [_rule("CurrencyCode", [_category("IDENTIFIER", tokens[start_idx + 1].lexeme)],
                                                  "CurrencyCode ::= IDENTIFIER")], "OptCode ::= CurrencyCode")
                   if code_present else _rule("OptCode", [], "OptCode ::= epsilon"))
            core = _rule("CurrencyDecl", [keyword, opt], "CurrencyDecl ::= p.currency OptCode")
        else:
            code = _rule("CurrencyCode", [_category("IDENTIFIER", tokens[start_idx + 1].lexeme)], "CurrencyCode ::= IDENTIFIER")
            core = _rule("CurrencyDecl", [keyword, code], "CurrencyDecl ::= currency CurrencyCode")
        return _simple(core, "CurrencyDecl")

    if kind == "PeriodDecl":
        start_idx = token_index[(node.line, node.col)][0]
        has_for = start_idx + 1 < len(tokens) and tokens[start_idx + 1].type == T_NOISE
        opt_for = _rule("OptFor", ["for"], "OptFor ::= for") if has_for else _rule("OptFor", [], "OptFor ::= epsilon")
        core = _rule("PeriodDecl", [keyword, opt_for, _category("IDENTIFIER", data["name"]),
                                    _category("DATE_LITERAL", data["start"]),
                                    _category("DATE_LITERAL", data["end"])],
                     "PeriodDecl ::= period OptFor IDENTIFIER DATE_LITERAL DATE_LITERAL")
        return _simple(core, "PeriodDecl")

    if kind == "Assign":
        core = _rule("AssignStmt", [_category("IDENTIFIER", data["name"]), "=", _expr("Expr", data["value"])],
                     "AssignStmt ::= IDENTIFIER = Expr")
        return _simple(core, "AssignStmt")
    if kind == "Show":
        return _simple(_rule("ShowStmt", [keyword, _expr("Expr", data["value"])], "ShowStmt ::= show Expr"), "ShowStmt")
    if kind == "Read":
        core = _rule("ReadStmt", [keyword, _category("IDENTIFIER", data["name"])], "ReadStmt ::= read IDENTIFIER")
        return _simple(core, "ReadStmt")
    if kind == "Approve":
        keyword_idx = token_index[(node.line, node.col)][0]
        checker = tokens[keyword_idx + 2].lexeme
        core = _rule("ApproveStmt", [keyword, _category("IDENTIFIER", data["name"]), checker,
                                     _category("TEXT_LITERAL", '"%s"' % data["checker"])],
                     "ApproveStmt ::= approve IDENTIFIER checker TEXT_LITERAL")
        return _simple(core, "ApproveStmt")
    if kind == "Reverse":
        core = _rule("ReverseStmt", [keyword, _category("IDENTIFIER", data["name"]),
                                     _category("IDENTIFIER", data["period"])],
                     "ReverseStmt ::= reverse IDENTIFIER IDENTIFIER")
        return _simple(core, "ReverseStmt")
    if kind == "Lock":
        core = _rule("LockStmt", [keyword, _category("IDENTIFIER", data["period"])], "LockStmt ::= lock IDENTIFIER")
        return _simple(core, "LockStmt")
    if kind == "Transaction":
        lines = [_txn_line(child, tokens, token_index) for child in data["lines"]]
        txns = _list("TxnLineList", "TxnLine", lines, "TxnLineList ::= TxnLine TxnLineList | epsilon")
        core = _rule("TransactionStmt", [keyword, _category("IDENTIFIER", data["name"]),
                                         _category("IDENTIFIER", data["period"]), "[", txns, "]"],
                     "TransactionStmt ::= transaction IDENTIFIER IDENTIFIER [ TxnLineList ]")
        return _rule("Stmt", [_rule("BlockStmt", [core], "BlockStmt ::= TransactionStmt")], "Stmt ::= BlockStmt")
    if kind == "When":
        branches = data["branches"]
        first = branches[0]
        core = _rule("WhenStmt", [keyword, _expr("Expr", first.data["cond"]), _block(first.data["body"], tokens, token_index),
                                  _otherwise(branches, 1, data["otherwise"], tokens, token_index)],
                     "WhenStmt ::= when Expr Block OtherwisePart")
        return _rule("Stmt", [_rule("BlockStmt", [core], "BlockStmt ::= WhenStmt")], "Stmt ::= BlockStmt")
    if kind == "Repeat":
        core = _rule("RepeatStmt", [keyword, _category("IDENTIFIER", data["counter"]),
                                    _rule("Bound", [_category("COUNT_LITERAL", data["start"])], "Bound ::= COUNT_LITERAL"),
                                    _rule("Bound", [_category("COUNT_LITERAL", data["end"])], "Bound ::= COUNT_LITERAL"),
                                    _block(data["body"], tokens, token_index)],
                     "RepeatStmt ::= repeat IDENTIFIER Bound Bound Block")
        return _rule("Stmt", [_rule("BlockStmt", [core], "BlockStmt ::= RepeatStmt")], "Stmt ::= BlockStmt")
    raise ValueError("Cannot derive statement node %s" % kind)


def _simple(core, alternative):
    return _rule("Stmt", [_rule("SimpleStmt", [core], "SimpleStmt ::= %s" % alternative), ";"],
                 "Stmt ::= SimpleStmt ;")


def _list(list_symbol, item_symbol, items, rule):
    if not items:
        return _rule(list_symbol, [], rule)
    tail = _list(list_symbol, item_symbol, items[1:], rule)
    return _rule(list_symbol, [items[0], tail], rule)


def _block(statements, tokens, token_index):
    body = [_stmt(statement, tokens, token_index) for statement in statements]
    return _rule("Block", ["[", _list("StmtList", "Stmt", body, "StmtList ::= Stmt StmtList | epsilon"), "]"],
                 "Block ::= [ StmtList ]")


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
        branch_idx = token_index[(branch.line, branch.col)][0]
        when_keyword = tokens[branch_idx].lexeme
        otherwise_keyword = tokens[_otherwise_index(branches[index - 1], tokens, token_index)].lexeme
        tail = _rule("OtherwiseTail", [when_keyword, _expr("Expr", branch.data["cond"]),
                                       _block(branch.data["body"], tokens, token_index), next_part],
                     "OtherwiseTail ::= when Expr Block OtherwisePart")
        return _rule("OtherwisePart", [otherwise_keyword, tail], "OtherwisePart ::= otherwise OtherwiseTail | epsilon")
    if otherwise_body is None:
        return _rule("OtherwisePart", [], "OtherwisePart ::= epsilon")
    else_node = _rule("OtherwiseTail", [_block(otherwise_body, tokens, token_index)], "OtherwiseTail ::= Block")
    last = branches[-1]
    otherwise_keyword = tokens[_otherwise_index(last, tokens, token_index)].lexeme
    return _rule("OtherwisePart", [otherwise_keyword, else_node], "OtherwisePart ::= otherwise OtherwiseTail | epsilon")


def _txn_line(node, tokens, token_index):
    data = node.data
    token = _token_at(node, token_index)
    keyword = token.lexeme if token else node.kind.lower()
    start_idx = token_index[(node.line, node.col)][0]
    next_lexeme = tokens[start_idx + 1].lexeme if start_idx + 1 < len(tokens) else None
    if node.kind == "Maker":
        core = _rule("MakerLine", [keyword, _category("TEXT_LITERAL", '"%s"' % data["who"]), ";"],
                     "MakerLine ::= maker TEXT_LITERAL")
    elif node.kind == "Evidence":
        opt = ["for"] if next_lexeme == "for" else []
        core = _rule("EvidenceLine", [keyword, _rule("ForOpt", opt, "ForOpt ::= for | epsilon"),
                                      _category("TEXT_LITERAL", '"%s"' % data["ref"]), ";"],
                     "EvidenceLine ::= evidence ForOpt TEXT_LITERAL")
    elif node.kind in ("Debit", "Credit"):
        noise = ("to" if node.kind == "Debit" else "from")
        opt = [noise] if next_lexeme == noise else []
        rule_name = "DebitLine" if node.kind == "Debit" else "CreditLine"
        opt_name = "ToOpt" if node.kind == "Debit" else "FromOpt"
        core = _rule(rule_name, [keyword, _rule(opt_name, opt, "%s ::= %s | epsilon" % (opt_name, noise)),
                                _category("IDENTIFIER", data["account"]), _category("MONEY_LITERAL", data["amount"]), ";"],
                     "%s ::= %s %s IDENTIFIER MONEY_LITERAL ;" % (rule_name, node.kind.lower(), opt_name))
        return _rule("TxnLine", [core], "TxnLine ::= MakerLine | EvidenceLine | DebitLine | CreditLine | VatLine")
    elif node.kind == "Vat":
        rate = (_rule("RateOpt", [_category("RATE_LITERAL", data["rate"])], "RateOpt ::= RATE_LITERAL | epsilon")
                if data["rate"] else _rule("RateOpt", [], "RateOpt ::= RATE_LITERAL | epsilon"))
        core = _rule("VatLine", [keyword, _category("IDENTIFIER", data["account"]), rate,
                                 _category("MONEY_LITERAL", data["base"]), ";"],
                     "VatLine ::= vat IDENTIFIER RateOpt MONEY_LITERAL ;")
    else:
        raise ValueError("Cannot derive transaction line %s" % node.kind)
    return _rule("TxnLine", [core], "TxnLine ::= MakerLine | EvidenceLine | DebitLine | CreditLine | VatLine")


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


def _derive(root, rightmost):
    def reset(node):
        if isinstance(node, str):
            return
        node.expanded = False
        for child in node.children:
            reset(child)

    reset(root)
    lines = ["<%s>" % root.symbol]
    while True:
        current = _unexpanded(root, rightmost)
        if current is None:
            break
        current.expanded = True
        sentence = " ".join(_frontier(root)) or "epsilon"
        lines.append("=> %s    [%s]" % (sentence, current.rule))
    return "\n".join(lines)


def format_derivations(program, tokens):
    """Render LMD and RMD for every top-level statement in a valid program."""
    token_index = {(token.line, token.col): (i, token) for i, token in enumerate(tokens)}
    statements = program.data["statements"]
    if not statements:
        return "No statements to derive."
    sections = []
    for number, statement in enumerate(statements, 1):
        root = _stmt(statement, tokens, token_index)
        start = token_index[(statement.line, statement.col)][0]
        end = (token_index[(statements[number].line, statements[number].col)][0]
               if number < len(statements) else len(tokens))
        expected = [token.lexeme for token in tokens[start:end]]
        if _terminal_yield(root) != expected:
            raise ValueError("The %s derivation does not yield its exact source statement" % statement.kind)
        sections.append("Example %d: %s\n\nLeftmost derivation:\n%s\n\nRightmost derivation:\n%s" %
                        (number, statement.kind, _derive(root, False), _derive(root, True)))
    return "\n\n".join(sections)
