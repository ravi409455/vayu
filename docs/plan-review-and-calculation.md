# Review form, Calculation and Show answer

Agreed with the owner on 2026-12-02 (requirements interview, then prototype `docs/prototypes/ops-review.html`, approved).

## What

- **Review**: a fourth system form beside check-in and wrap-up. It is built in the same form builder
  (pages > sections > questions), and Ops fill it on a booking's new **Review** tab, on the web and in
  the Ops phone app. Experts never see it in any way. It opens once the booking is Completed, with one
  Review per booking (for the inspection Ops keep after a conflict). One permission covers it: **Fill review**.
  Nothing is special about its questions: today's content is expert pay (T-shirt, on time, conveyance,
  total fee, Approved?), but Admin can change all of it. Under each answer someone set, the tab shows
  who set it and when.
- The old **Review** tab (Key Checks and ratings) is renamed **Ratings**.
- **Calculation**: a new question type for every form, including on the expert's phone. It holds an
  Excel-style formula over answers from the booking, check-in, inspection, wrap-up and Review forms.
- **Show answer**: a new read-only question type that shows another form's answer (any kind of
  question, photos and videos included) inside this form.
- Every question can have a **default** worked out by a formula, which the person filling the form confirms
  or changes.
- Outputs: Review answers can be filtered and shown as columns in the bookings list, exported for
  payouts, read through the API (with a permission), and placed in the report by Admin.

## Status

PR 1 (formula engine + Calculation): PR #107. PR 2 (Review form, tab, Show answer, defaults,
Fill review, who answered, Ratings rename) and 3 (Review on the Ops phone): all in PR #107 (one PR,
owner's choice), and part 4: Review answers in the bookings list filter, the Review in the read API, Review questions in the report designer. The Payouts page built for pay was removed the same day for generic **Reports** (REQUIREMENTS §5.6): templates of booking columns downloaded as Excel.

## Build order

1. **This PR: formula engine + Calculation** (server, web, phone; shared test cases).
2. Review form + tab + Show answer + defaults + Fill review + "who answered" + Ratings rename.
3. Review in the Ops phone app.
4. Bookings list filter/columns, payout export, API, report designer.

## The formula language

The person writing it sees question names, e.g.
`IF({Booking · Inspection type} = "PPI", 600, 400) + {Conveyance}`. The builder turns names into
stable references before saving, so renaming a question never breaks a formula; what is stored is
`IF({booking.inspection_type} = "PPI", 600, 400) + {review.conveyance}`.

| | |
|---|---|
| Numbers | `12`, `4.5` |
| Text | `"Yes"` (double quotes; `""` inside means one quote) |
| Answers | `{form.key}`; form is booking, start, inspection, end or review |
| Facts (Review only) | `{timing.late_minutes}` and the other timing facts; `{expert.travel_rate}`, the assigned expert's ₹ per km (Admin › Users), empty while not set |
| Arithmetic | `+ - * /`, unary `-`, brackets |
| Compare | `= <> < > <= >=` (they give TRUE or FALSE) |
| Functions | `IF(test, then, else)`, `AND(a, …)`, `OR(a, …)`, `NOT(a)`, `ROUND(n, places)`, `MIN(a, …)`, `MAX(a, …)`, `ABS(n)` |
| Words | `TRUE`, `FALSE`; function names and TRUE/FALSE in any case |

Precedence, from lowest: comparisons, `+ -`, `* /`, unary `-`. Operators of the same level read left to right.
A formula is at most 2,000 characters and 64 levels of brackets deep.

### Values

What an answer becomes inside a formula:

| Question type | Value |
|---|---|
| Number, Money, Calculation | number |
| Yes / No | TRUE / FALSE |
| Choose one | the option, which equals both its key and its label (case ignored) |
| Short / long text, phone, date, time, date and time, master list, form choice | text |
| Choose several, user, photos, videos, files, signature, GPS, picture, Key Check, rating, Show answer | not allowed (design-time error) |

- `=` and `<>` compare numbers as numbers and text without regard to case. TRUE equals `"Yes"` and FALSE
  equals `"No"`, so `{T-shirt} = "Yes"` and `IF({T-shirt}, …)` both work. Values of different kinds are never equal.
- `< > <= >=` work on two numbers or two texts (dates are ISO text, so they order correctly); anything
  else is an error.
- Arithmetic needs numbers. `IF`, `AND`, `OR` and `NOT` need TRUE/FALSE (Yes/No answers count).
- `IF` works out only the branch it takes.
- An empty answer a formula needs makes it wait (shown as "Waiting for …"); there is no "empty counts as 0".
  A number a formula must always have gets a default (the Review's Adjustment ₹ starts at 0).

### Result

The formula is always worked out in full, from one place. It gives one of three results:

- **a number**, rounded to the question's `decimals` (0 to 4, default 0), halves away from zero;
- **waiting**, when an answer the formula needs is empty: `Waiting for Conveyance`. An answer only in
  an `IF` branch that isn't taken is not needed (owner, 2026-12-08: a cancelled booking's fee must not
  wait for the bonus answers). While the `IF` condition itself is empty, both branches count;
- **error**, with a code: `DIVIDE_BY_ZERO`, `NOT_A_NUMBER` (arithmetic on text), `NOT_YES_NO` (IF/AND/OR/NOT on a
  non-boolean), `CANT_COMPARE`, `NOT_A_NUMBER_RESULT` (the whole formula gives text or TRUE/FALSE).

Hidden questions count as empty. A Calculation may use another Calculation, but not in a loop: the
builder refuses cycles.

Numbers are 64-bit floats while working. The final rounding is decimal: first to 15 significant
digits (this removes float noise such as 1.005 being stored as 1.00499…), then half away from zero to the
places asked. All three platforms do the same, and the shared cases check it.

### Where it runs

- **Server** (Python): parses and checks the formula when the form is saved, and stores the parsed
  tree beside the text (`config.ast`). It works the value out every time answers are saved, using all
  parts of the inspection and the booking. The stored answer is always the server's value; what a phone
  sends for a Calculation is ignored. When the booking's answers change, the inspection's Calculations
  are worked out again.
- **Web** (TypeScript): has the parser (for the builder: live errors and "try it") and the evaluator (live
  value while filling).
- **Phone** (Kotlin): evaluator only, working from `config.ast`. It updates live as the expert answers.
- `shared/formula-vectors/` holds the cases all three must pass: `parse_vectors.json` (text to tree or
  error; Python and TypeScript) and `eval_vectors.json` (tree and answers to result; all three).

### Settled while building (PR 1)

- **What a formula may name**, the same as rules: its own form, the booking, and for an
  inspection form the check-in and wrap-up it includes. A check-in or wrap-up formula can't name
  inspection answers, since there is one form per inspection type. Review (PR 2) will name them all.
- **What a formula can't use:** photos, videos, files, signatures, GPS, several choices, users,
  Key Checks and ratings. The builder lists only what a formula can use.
- **Rules (show/hide, required) can't use a Calculation:** it is worked out after them.
- **Two passes:** the parts of an inspection are checked once more when a Calculation reads
  another part's Calculation (an inspection formula using a wrap-up total).
- **A choice named by its label:** this works for the form's own choices, and on the server for
  other forms (their latest versions). Keys always work, everywhere.
- **Ops' overwrite** is an answer edit: it needs permission to edit submissions and edit access
  to that question for the role at that stage, and it is logged like any answer edit. Typed-over
  values of questions hidden from a role are not returned to that role.

### Ops can overwrite

This is a per-question setting, off by default. When it is on, Ops can type over the worked-out value
on the web, and **Back to calculated** undoes it. The typed value is kept in the inspection's overrides,
just as Key Checks keep theirs, and stays until someone goes back to the calculated value. It isn't offered
on the booking form, which has no overrides.
