# LEDGR grammar

The analyzer uses the following productions. `ε` is the empty string. `IDENTIFIER` and the literal categories are tokens produced by the lexer; the derivation output expands them to the exact lexeme from the source.

## Programs and statements

```text
Program       ::= StmtList
StmtList      ::= Stmt StmtList | ε
Stmt          ::= SimpleStmt ; | BlockStmt
SimpleStmt    ::= VarDecl | AccountDecl | CurrencyDecl | PeriodDecl
                | ShowStmt | ReadStmt | AssignStmt | ApproveStmt
                | ReverseStmt | LockStmt
BlockStmt     ::= TransactionStmt | WhenStmt | RepeatStmt
Block         ::= [ StmtList ]

VarDecl       ::= DataType IDENTIFIER | DataType IDENTIFIER = Expr
DataType      ::= money | text | date | count
AccountDecl   ::= account IDENTIFIER : AccountType
AccountType   ::= asset | liability | equity | income | expense
CurrencyDecl  ::= currency CurrencyCode | p.currency OptCode
OptCode       ::= CurrencyCode | ε
CurrencyCode  ::= IDENTIFIER
PeriodDecl    ::= period OptFor IDENTIFIER DATE_LITERAL DATE_LITERAL
OptFor        ::= for | ε
AssignStmt    ::= IDENTIFIER = Expr
ShowStmt      ::= show Expr
ReadStmt      ::= read IDENTIFIER
ApproveStmt   ::= approve IDENTIFIER checker TEXT_LITERAL
ReverseStmt   ::= reverse IDENTIFIER IDENTIFIER
LockStmt      ::= lock IDENTIFIER
```

The lexer and parser accept the `p.` form for keywords. A localized currency declaration may omit its code; a standard `currency` declaration requires one. The supplied lexer also reports a file that mixes localized and standard keyword forms.

## Control statements

```text
WhenStmt       ::= when Expr Block OtherwisePart
OtherwisePart  ::= otherwise OtherwiseTail | ε
OtherwiseTail  ::= Block | when Expr Block OtherwisePart
RepeatStmt     ::= repeat IDENTIFIER Bound Bound Block
Bound          ::= COUNT_LITERAL
```

## Transactions

```text
TransactionStmt ::= transaction IDENTIFIER IDENTIFIER [ TxnLineList ]
TxnLineList     ::= TxnLine TxnLineList | ε
TxnLine         ::= MakerLine | EvidenceLine | DebitLine | CreditLine | VatLine
MakerLine       ::= maker TEXT_LITERAL ;
EvidenceLine    ::= evidence ForOpt TEXT_LITERAL ;
DebitLine       ::= debit ToOpt IDENTIFIER MONEY_LITERAL ;
CreditLine      ::= credit FromOpt IDENTIFIER MONEY_LITERAL ;
VatLine         ::= vat IDENTIFIER RATE_LITERAL MONEY_LITERAL ;
                  | p.vat IDENTIFIER RateOpt MONEY_LITERAL ;
ForOpt          ::= for | ε
ToOpt           ::= to | ε
FromOpt         ::= from | ε
RateOpt         ::= RATE_LITERAL | ε
```

Transaction blocks end at `]` without a trailing semicolon. Each transaction line requires its own semicolon. The standard `vat` line must give its rate; only the localized `p.vat` may leave it out (it defaults to 12%), in the same way that only `p.currency` may leave out its code.

## Expressions

```text
Expr       ::= OrExpr
OrExpr     ::= OrExpr or AndExpr | AndExpr
AndExpr    ::= AndExpr and NotExpr | NotExpr
NotExpr    ::= not NotExpr | EqExpr
EqExpr     ::= EqExpr EqOp RelExpr | RelExpr
RelExpr    ::= RelExpr RelOp AddExpr | AddExpr
AddExpr    ::= AddExpr AddOp MulExpr | MulExpr
MulExpr    ::= MulExpr MulOp UnaryExpr | UnaryExpr
UnaryExpr  ::= - UnaryExpr | PowExpr
PowExpr    ::= Primary ^ UnaryExpr | Primary
Primary    ::= IDENTIFIER | COUNT_LITERAL | MONEY_LITERAL | RATE_LITERAL
             | DATE_LITERAL | TEXT_LITERAL | ( Expr )
EqOp       ::= == | !=
RelOp      ::= < | <= | > | >=
AddOp      ::= + | -
MulOp      ::= * | /
```

Precedence from highest to lowest is `^`, unary `-`, `* /`, `+ -`, relational operators, equality operators, `not`, `and`, `or`. Exponentiation, unary `-`, and `not` associate right to left; the other binary operators associate left to right.

## Why the grammar is not ambiguous

- Every statement starts with its own keyword, data type, or `IDENTIFIER =`, so there is only one
  way to choose the production for a statement.
- Every block is enclosed in `[ ]`, so an `otherwise` always belongs to the `]` just before it
  (there is no "dangling else").
- The expression grammar has one nonterminal per precedence level. Left-associative operators use
  left recursion (`AddExpr ::= AddExpr AddOp MulExpr`), and `^`, unary `-` and `not` use right
  recursion, so every expression has exactly one parse tree.

The analyzer checks this for each statement it derives: the leftmost and the rightmost derivation
apply the same productions (in a different order) and build the same parse tree.

## Semantic rules

These rules are checked after parsing, from the program text alone. Each error message starts
with its code.

| Code | Rule |
|------|------|
| E01 | A transaction must balance: total debits equal total credits, and a VAT line counts as a credit. |
| E02 | The checker in `approve` must not be the maker of the transaction. |
| E03 | No transaction or reversal may post into a period that an earlier top-level `lock` closed. |
| E04 | Every transaction needs at least one `evidence` line. |
| E05 | An identifier must start with an uppercase letter (reported by the lexer). |
| E06 | An account must be declared before a transaction line uses it. |
| E07 | A standard-form program that uses accounts, periods or transactions must declare a `currency`. |
| E08 | A period must be declared before a transaction, `reverse` or `lock` names it. |
| E09 | `approve` and `reverse` must name a transaction that is declared before them. |
| E10 | A variable must be declared before it is used, assigned or read. |
| E11 | A name may be declared only once (variables in the same block; accounts, periods and transactions anywhere). |
| E12 | A transaction has exactly one `maker` line. |
| E13 | A date must exist on the calendar, and a period cannot end before it starts. |
| E14 | Types must match: `money` accepts money or count values; `count`, `date` and `text` accept only their own type; arithmetic needs numbers (a date may be moved by a count, and two dates may be subtracted); `and`, `or`, `not` and a `when` condition need a true/false comparison. |

Accounts, periods, transactions and the currency belong to the whole ledger. A variable belongs to
the block that declares it, and a `repeat` counter exists only inside its block.
