# Scientific Agent Skills

Consolidated, model-agnostic Agent Skills for AI4Science workflows — covering literature and database retrieval, crystal structure & PXRD analysis, and deterministic scientific writing & visualization.

## Included Skills (3)

| Skill | Version | Scope | Replaces / Consolidates |
|---|---|---|---|
| [`scientific-research-retrieval`](./scientific-research-retrieval/SKILL.md) | 1.0.0 | Multi-source academic literature search, bidirectional DOI/SI/Source Data tracing, legal OA acquisition, SHA-256 verification, Class A–D provenance grading, and 80+ public scientific databases | `scientific-discovery`, `paper-lookup`, `database-lookup`, `materials-investigation` |
| [`materials-pxrd-analysis`](./materials-pxrd-analysis/SKILL.md) | 1.0.0 | Crystal structure validation/conversion (`pymatgen`), symmetry sensitivity, phase diagrams, Materials Project dry-run queries, Bragg/PXRD simulation, peak extraction, blind indexing, phase screening, and staged Le Bail / Rietveld fitting | `pxrd-analysis-skill`, `pymatgen` |
| [`scientific-writing-visualization`](./scientific-writing-visualization/SKILL.md) | 1.0.2 | Deterministic local toolchain for academic prose linting (`Vale`, `LanguageCheck`, `rumdl`), publication plotting (`SciencePlots`, `cmcrameri`), diagram export (`Draw.io`, `Inkscape`, `VESTA`, `PlotNeuralNet`), PDF parsing, bibliography checking, and Pandoc/Typst/Quarto/LaTeX typesetting | Standalone multi-file skill (`SKILL.md` + `scripts/toolkit_cli.py` + `references/execution.md` + `examples/minimal_example.py`) |

## Companion Repositories

Executable CLI suites and test harnesses for the retrieval and PXRD modules are maintained in their dedicated repositories:
- [Frysland-2024/scientific-discovery-skill](https://github.com/Frysland-2024/scientific-discovery-skill)
- [Frysland-2024/pxrd-analysis-skill](https://github.com/Frysland-2024/pxrd-analysis-skill)

## Local Deployment Layout (Reference)

```text
E:\Environments\
├── projects\ai4science-xrd\.venv\     # Managed Python 3.11 environment
├── tools\scientific_toolkit\          # Local deterministic binaries & TOOL_REGISTRY.json
└── agent_skills\                      # Local skill directories & executable scripts
```

Override defaults on another machine with `AI4SCIENCE_TOOLKIT_ROOT` and `AI4SCIENCE_PYTHON`.

## License

MIT License. See [LICENSE](./LICENSE).
