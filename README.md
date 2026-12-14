# LEDGR Syntax Analyzer

A small desktop app that checks `.ledgr` programs. It reports every lexical, syntax and semantic
error with its line, column, the source line and a caret under the problem. For a program with
valid syntax it also shows the leftmost and rightmost derivation and the parse tree of every
statement.

## Run

Install Python 3 with Tkinter, then run:

```sh
python ledgr_analyzer.py
```

Choose a `.ledgr` file in the file picker.

- **Errors**: every problem, in source order, for example
  `Line 1, col 22: missing ';' after declaration`. Semantic errors start with their code
  (E01–E14, listed in `GRAMMAR.md`).
- **Derivations**: leftmost and rightmost derivations of each statement, each step labelled with
  the production it applies, and a check that both build the same parse tree. Programs of two or
  three statements also get a derivation of the whole program from `<Program>`.
- **Parse trees**: the parse tree of each statement.

Choose **Open file** to analyze another file. To print the same report in a terminal:

```sh
python ledgr_analyzer.py examples/full_program.ledgr --derivations --trees
python ledgr_lexer.py examples/full_program.ledgr      # token table only
```

## Project files

- `ledgr_analyzer.py` — file picker, results window and terminal report.
- `ledgr_lexer.py` — lexical analysis (tokens and lexical errors).
- `ledgr_parser_statement.py`, `ledgr_expression.py` — syntax analysis and error recovery.
- `ledgr_semantic.py` — semantic rules E01–E14.
- `ledgr_derivation.py` — leftmost and rightmost derivations and parse trees.
- `GRAMMAR.md` — production rules, why the grammar is not ambiguous, and the semantic rules.
- `examples/` — a valid program, syntax error examples, and `semantic_errors.ledgr`.
- `tests/` — lexer, analyzer, error-recovery and semantic regression tests.

Run the tests with:

```sh
python -m unittest discover -s tests -v
```
