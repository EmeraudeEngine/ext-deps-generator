# Run database

One file per run: a measurement, a validation on another machine, an A/B comparison or a test series. A run is
history, not knowledge: a trap or a decision it reveals is also written into `AGENTS.md` or the topic doc, which link
back to the run file.

- Name: `YYYY-MM-DD-<platform>-<subject>.md`, lowercase kebab-case. `<platform>` is the hardware under test (the GPU
  or SoC), or `multi` when several platforms are compared.
- Machines are described by their hardware only: CPU, RAM, GPU, OS, driver. Never a host name, a login, an e-mail, a
  person's name, a LAN address or a user path. Never the name of a downstream application.
- Frozen once written: never edited, never deleted. A newer run on the same subject names the old one in
  `supersedes:`; a mistake found later is a new run file that says so.
- Mandatory front-matter: `id` (== file name), `title`, `date`, `kind` (`measurement` | `validation` | `ab` |
  `test-series`), `machines` (hardware, os, driver), `build`, `heads`, `idle`, `supersedes`, `tags`.
- Body: **Goal**, **Setup**, **Results** (raw numbers), **Observations**, **References**.
