#!/usr/bin/env python3
"""Choose a .ledgr file and view its errors, grammar derivations and parse trees.

    python ledgr_analyzer.py                 open the window and pick a file
    python ledgr_analyzer.py program.ledgr   print the report in the terminal instead
"""

import sys
from pathlib import Path

from ledgr_derivation import format_derivations, format_parse_trees
from ledgr_semantic import analyze


def format_errors(errors, source):
    lines = source.splitlines()
    reports = []
    for error in errors:
        line, col = error["line"], error["col"]
        reports.append("Line %d, col %d: %s" % (line, col, error["message"]))
        if 1 <= line <= len(lines):
            number = "%4d" % line
            reports.append("%s | %s" % (number, lines[line - 1].rstrip("\r\n").replace("\t", " ")))
            reports.append("%s | %s^" % (" " * len(number), " " * max(col - 1, 0)))
        reports.append("")
    reports.append("%d error%s found." % (len(errors), "" if len(errors) == 1 else "s"))
    return "\n".join(reports)


def report(source):
    """(status, errors text, derivations text, parse trees text) for a program."""
    tree, tokens, errors, syntax_ok = analyze(source)
    if not syntax_ok:
        unavailable = "Available when the file has no lexical or syntax errors."
        status = "Invalid: %d error(s). See the Errors tab." % len(errors)
        return status, format_errors(errors, source), unavailable, unavailable
    derivations = format_derivations(tree, tokens)
    trees = format_parse_trees(tree, tokens)
    if errors:
        status = ("Valid syntax, but %d semantic error(s) break the rules of LEDGR. "
                  "Derivations and parse trees are still shown." % len(errors))
        return status, format_errors(errors, source), derivations, trees
    return ("Valid program: no lexical, syntax or semantic errors.", "No errors found.",
            derivations, trees)


class Analyzer:
    def __init__(self, root):
        import tkinter as tk
        from tkinter import ttk
        self.tk = tk
        self.root = root
        root.title("LEDGR Syntax Analyzer")
        root.geometry("1000x700")
        root.minsize(700, 450)

        header = ttk.Frame(root, padding=12)
        header.pack(fill="x")
        self.filename = ttk.Label(header, text="Choose a .ledgr file")
        self.filename.pack(side="left", fill="x", expand=True)
        ttk.Button(header, text="Open file", command=self.open_file).pack(side="right")

        self.status = ttk.Label(root, text="Select a .ledgr file to analyze.", padding=(12, 4))
        self.status.pack(fill="x")

        self.results = ttk.Notebook(root)
        self.results.pack(fill="both", expand=True, padx=12, pady=10)
        self.errors = self._text_tab("Errors")
        self.derivations = self._text_tab("Derivations")
        self.trees = self._text_tab("Parse trees")
        root.after(100, self.open_file)

    def _text_tab(self, title):
        from tkinter import ttk
        frame = ttk.Frame(self.results)
        self.results.add(frame, text=title)
        text = self.tk.Text(frame, wrap="none", font=("Consolas", 10), padx=10, pady=8, state="disabled")
        vertical = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        horizontal = ttk.Scrollbar(frame, orient="horizontal", command=text.xview)
        text.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        text.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        return text

    @staticmethod
    def _set_text(widget, value):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        widget.configure(state="disabled")

    def open_file(self):
        from tkinter import filedialog
        filename = filedialog.askopenfilename(
            parent=self.root,
            title="Choose a LEDGR source file",
            filetypes=(("LEDGR files", "*.ledgr"), ("All files", "*.*")),
        )
        if filename:
            self.analyze(filename)

    def analyze(self, filename):
        from tkinter import messagebox
        path = Path(filename)
        try:
            source = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as error:
            messagebox.showerror("Cannot open file", str(error), parent=self.root)
            return
        try:
            status, errors, derivations, trees = report(source)
        except Exception as error:          # never leave the window showing an old result
            messagebox.showerror("Analyzer error", "Could not analyze this file:\n%s" % error, parent=self.root)
            return
        self.filename.configure(text=str(path))
        ok = status.startswith("Valid program")
        self.status.configure(text=status, foreground="#067647" if ok else "#b42318")
        self._set_text(self.errors, errors)
        self._set_text(self.derivations, derivations)
        self._set_text(self.trees, trees)
        self.results.select(1 if ok else 0)


def main(argv):
    if len(argv) > 1:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")    # for the tree lines and the epsilon
        source = Path(argv[1]).read_text(encoding="utf-8")
        status, errors, derivations, trees = report(source)
        print(status + "\n\n" + errors)
        if "--derivations" in argv:
            print("\n" + derivations)
        if "--trees" in argv:
            print("\n" + trees)
        return 0 if status.startswith("Valid program") else 1
    import tkinter as tk
    root = tk.Tk()
    Analyzer(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
