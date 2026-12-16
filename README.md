# Movie Ticketing Kiosk DFA

CS 3110 — Project 1, Group 9

## What the project is

A table-driven deterministic finite automaton for a movie ticketing kiosk. The kiosk supports movie selection, seat reservations, cash (with change), card and e-wallet payments, error recovery and ticket dispensing through a terminal or browser GUI. The final DFA has seven states and eight input symbols. Its transition function is stored in `model/kiosk.json`; the original eight-state draft is in `model/kiosk_draft.json`.

## Prerequisites

- Python 3.9 or newer
- Git (to clone the repository)
- A web browser for the optional GUI

No third-party Python runtime dependencies are required.

## Build

Clone the repository and enter the project directory:

```sh
git clone https://github.com/Krabby-Patties/Movie-Kiosk-DFA.git
cd Movie-Kiosk-DFA
```

No compilation or dependency installation is needed.

## Run on one input

From the repository root on Windows PowerShell:

```powershell
$env:PYTHONPATH = "src"
python -m kiosk --run "m s p t"
python -m kiosk --run "p"
```

The first command accepts and the second rejects. Start the browser GUI or interactive command-line kiosk using either:

```powershell
python -m kiosk --gui
python -m kiosk
```

On macOS/Linux, first run `export PYTHONPATH=src` and substitute `python3` for `python`.

The browser GUI opens at http://127.0.0.1:8000/ by default. Press Ctrl+C to stop it. Example demo payment credentials: card 4242 4242 4242 4242; wallet alice@pay. Use `--fault capture` or `--fault seat-race` with the GUI to simulate an error after payment and demonstrate recovery.

## Reproduce the report's tables

Run the 36 test cases:

```sh
python -m tests.run_test_table
```

Expected last line: `test strings: 36/36 pass`.

To regenerate all recorded formal-model tables, tests, worked traces and minimization results in one command (from the repository root; no PYTHONPATH setup required):

```sh
python -m tests.generate_results
```

On macOS/Linux, use `python3` in place of `python` if necessary. Both commands return a nonzero exit status if a test verdict or final state differs from its expected result.

The generated evidence is stored in `results/`:

- `formal_model.txt`: input alphabet and all cells of the transition table (Tables I and II).
- `minimization.txt`: all 21 marked state pairs in the final seven-state model, distinguishing suffixes and the quotient table (Table III).
- `test_table.txt`: expected and actual verdicts and final states for the 36 cases (Table IV).
- `traces.txt`: four worked traces.
- `minimization_draft.txt`: minimization of the original eight-state model, including the merged error-state pair and quotient table.

The test inputs and expected outcomes are in `tests/cases.csv`. The editable DFA diagram is in `docs/kiosk.drawio`; the finished report belongs at `docs/report.pdf`.

Generative AI Attribution

Cursor assisted with the creation of this README, and used for code-snippets and debugging of the Python codebase, especially graphical interface styling, automated test cases, and results-generation scripts. AI-assisted code was reviewed and integrated by members of Group 9.

The project is licensed under MIT (see `LICENSE`). 
