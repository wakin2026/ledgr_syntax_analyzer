# LEDGR Syntax Analyzer

A small desktop app for checking `.ledgr` syntax. It reports errors with a line, column, source line, and caret. For valid input, it displays leftmost and rightmost derivations for every top-level statement.

## Run

Install Python 3 with Tkinter, then run:

```sh
python ledgr_analyzer.py
```

Choose a `.ledgr` file in the file picker. The **Errors** tab shows syntax problems; the **Derivations** tab shows the grammar steps for valid programs. Choose **Open file** to analyze another file.

## Project files

- `ledgr_analyzer.py` — file picker and results window.
- `ledgr_lexer.py`, `ledgr_expression.py`, `ledgr_parser_statement.py` — syntax analysis.
- `ledgr_derivation.py` — leftmost and rightmost derivation output.
- `GRAMMAR.md` — production rules used by the analyzer.
- `examples/` — one valid program and two invalid examples.
- `tests/` — syntax, diagnostics, and derivation regression tests.

Run the regression suite with:

```sh
python -m unittest discover -s tests -v
```
