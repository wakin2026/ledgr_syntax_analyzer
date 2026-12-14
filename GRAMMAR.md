# LEDGR grammar

The analyzer uses the following productions. `IDENTIFIER` and the literal categories are tokens produced by the lexer; the derivation output expands them to the exact lexeme from the source.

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
VatLine         ::= vat IDENTIFIER RateOpt MONEY_LITERAL ;
ForOpt          ::= for | ε
ToOpt           ::= to | ε
FromOpt         ::= from | ε
RateOpt         ::= RATE_LITERAL | ε
```

Transaction blocks end at `]` without a trailing semicolon. Each transaction line requires its own semicolon.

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
