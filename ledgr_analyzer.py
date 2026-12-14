#!/usr/bin/env python3
"""Choose a .ledgr file and view its syntax errors or grammar derivations."""

from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from ledgr_derivation import format_derivations
from ledgr_lexer import tokenize
from ledgr_parser_statement import parse


def format_errors(errors, source):
    lines = source.splitlines()
    reports = []
    for error in errors:
        line, col = error["line"], error["col"]
        reports.append("Line %d, col %d: %s" % (line, col, error["message"]))
        if 1 <= line <= len(lines):
            number = "%4d" % line
            reports.append("%s | %s" % (number, lines[line - 1].rstrip("\r\n").replace("\t", " ")))
            reports.append("%s | %s^" % (" " * len(number), " " * (col - 1)))
        reports.append("")
    reports.append("%d error%s found." % (len(errors), "" if len(errors) == 1 else "s"))
    return "\n".join(reports)


class Analyzer:
    def __init__(self, root):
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
        root.after(100, self.open_file)

    def _text_tab(self, title):
        frame = ttk.Frame(self.results)
        self.results.add(frame, text=title)
        text = tk.Text(frame, wrap="none", font=("Consolas", 10), padx=10, pady=8, state="disabled")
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
        filename = filedialog.askopenfilename(
            parent=self.root,
            title="Choose a LEDGR source file",
            filetypes=(("LEDGR files", "*.ledgr"),),
        )
        if filename:
            self.analyze(filename)

    def analyze(self, filename):
        path = Path(filename)
        try:
            source = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as error:
            messagebox.showerror("Cannot open file", str(error), parent=self.root)
            return

        tree, errors = parse(source)
        self.filename.configure(text=str(path))
        if errors:
            self.status.configure(text="Invalid syntax: %d error(s). See the Errors tab." % len(errors), foreground="#b42318")
            self._set_text(self.errors, format_errors(errors, source))
            self._set_text(self.derivations, "Derivations are available when the file has valid syntax.")
            self.results.select(0)
        else:
            tokens, _ = tokenize(source)
            self.status.configure(text="Valid syntax. Leftmost and rightmost derivations are ready.", foreground="#067647")
            self._set_text(self.errors, "No syntax errors found.")
            self._set_text(self.derivations, format_derivations(tree, tokens))
            self.results.select(1)


def main():
    root = tk.Tk()
    Analyzer(root)
    root.mainloop()


if __name__ == "__main__":
    main()
