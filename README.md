# Scientific Agent Skills

Unified, self-contained repository of executable Agent Skills for materials science, crystallography, scientific literature/data retrieval, and academic writing & visualization.

## Included Skills

| Skill Directory | Scope | Included Assets |
|---|---|---|
| [`scientific-research-retrieval/`](./scientific-research-retrieval/) | Multi-source scientific literature, preprint, citation, open-access full text, crystal structure (CIF), experimental dataset, and public database API retrieval with reproducible provenance (18 scholarly APIs, 15 materials/discovery adapters, 80 documented databases). | `SKILL.md`, `references/`, `scripts/`, `tests/` |
| [`materials-pxrd-analysis/`](./materials-pxrd-analysis/) | Crystal structure analysis, `pymatgen` computation, and powder X-ray diffraction (PXRD) workflow: Bragg simulation, peak extraction, blind indexing (TREOR90/GSAS-II), multi-phase screening, and staged Le Bail / Rietveld refinement (GSAS-II/FullProf). | `SKILL.md`, `references/`, `scripts/`, `examples/`, `tests/`, `pytest.ini` |
| [`scientific-writing-visualization/`](./scientific-writing-visualization/) | Deterministic local toolkit for academic prose linting (Vale, LanguageCheck, rumdl), LaTeX/Typst/Quarto/Pandoc typesetting, `.bib` citation verification, PDF literature parsing, and publication-grade plotting/diagramming. | `SKILL.md`, `README.md`, `references/`, `scripts/`, `examples/` |

## Repository Layout

```text
scientific-agent-skills/
├── scientific-research-retrieval/
│   ├── SKILL.md
│   ├── references/
│   ├── scripts/
│   └── tests/
├── materials-pxrd-analysis/
│   ├── SKILL.md
│   ├── pytest.ini
│   ├── references/
│   ├── scripts/
│   ├── examples/
│   └── tests/
├── scientific-writing-visualization/
│   ├── SKILL.md
│   ├── README.md
│   ├── references/
│   ├── scripts/
│   └── examples/
├── LICENSE
└── README.md
```

## Quick Verification

### 1. Scientific Research Retrieval
Uses the Python 3.9+ standard library (`pymatgen` optional for `--verify-cif`):

```bash
python scientific-research-retrieval/scripts/discover.py preflight
python -m unittest discover -s scientific-research-retrieval/tests -v
```

### 2. Materials & PXRD Analysis
Requires `numpy`, `scipy`, `pymatgen`, and `matplotlib` (optional external engines: `GSAS-II`, `FullProf`, `TREOR90`):

```bash
python materials-pxrd-analysis/scripts/check_environment.py
python materials-pxrd-analysis/examples/generate_examples.py
pytest -c materials-pxrd-analysis/pytest.ini materials-pxrd-analysis/tests
```

### 3. Scientific Writing & Visualization
```bash
python scientific-writing-visualization/scripts/toolkit_cli.py status
```

## License

MIT License. See [`LICENSE`](./LICENSE).
