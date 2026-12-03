# Formula cases (normative for Python, TypeScript and Kotlin)

The language itself is described in `docs/plan-review-and-calculation.md`. Every platform must pass
every case here.

- `parse_vectors.json`: formula text, then either the tree it reads as or the error code. This file is
  run by Python and TypeScript; the phone never parses.
  `{name, text, ast}` or `{name, text, error}`
- `eval_vectors.json`: a tree and answers, then the result. This file is run by all three.
  `{name, text, ast, values, decimals, expected}`. `text` is there for reading only; `ast` is the
  input. `values` maps each reference to a number, text, `true`/`false`, `null` (empty) or
  `{"choice": [key, label]}`. `expected` is `{"value": n}`, `{"waiting": [refs]}` or
  `{"error": code}`. Values are compared as numbers (`3` equals `3.0`).

## Trees

`{"num": 1.5}` `{"text": "Yes"}` `{"bool": true}` `{"ref": "booking.city"}`
`{"op": "+", "args": [a, b]}`, where op is one of `+ - * / = <> < > <= >= neg`
(`neg` has one argument), and `{"fn": "IF", "args": [...]}`.
