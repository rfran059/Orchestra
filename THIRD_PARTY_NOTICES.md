# Third-party notices

Orchestra contains original code and wording written for this repository. It does not vendor or copy skill files, scripts, hooks, binaries, or configuration from the projects below. Their public materials were inspected for design ideas at the listed commits on 2026-12-19:

| Project | Pinned source | License observed |
|---|---|---|
| pstack (`cursor/plugins`) | `37a77f767cd0a409a746e00bff005f6a9166d218` | MIT in `pstack/LICENSE`; the wider repository has no single root license |
| mstack (`manjunani/mstack`) | `f1a6903eb63b893ad739ad0e06b2a267e293368e` | MIT |
| gstack (`garrytan/gstack`) | `919b0d549f12725ac7c5fcc0931e1345308a1f46` | MIT root; some upstream files carry Apache-2.0 notices |
| astack (`vahaah/astack`) | `0e29809e22b41a9c72ff2aeda561a5b6a20a7208` | MIT |

The conceptual borrowings and deliberate exclusions are recorded in [docs/prior-art.md](docs/prior-art.md). If a future change copies any upstream text or code, add its copyright, license text, commit hash, and modification note here before publishing.
