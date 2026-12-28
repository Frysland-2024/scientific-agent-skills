---
name: scientific-writing-visualization
description: Local deterministic toolkit for scientific writing, academic prose linting, publication-grade plotting, crystal/model diagramming, PDF literature parsing, citation verification, and LaTeX/Typst/Quarto/Pandoc typesetting under E:\Environments\tools\scientific_toolkit.
version: 1.0.2
---

# Scientific Writing & Visualization Skill (v1.0.2)

Reuse mature open-source scientific software and deterministic CLIs installed under `E:\Environments\tools\scientific_toolkit\` instead of re-implementing layout, linting, plotting, parsing, or citation checking from scratch.

## Quick Routing

| Task | Primary Local Tool(s) | Fallback / Notes |
|---|---|---|
| Editable method-diagram source | `Draw.io` CLI (`draw.io.exe --export`) + `Inkscape` (retain .drawio/SVG source; PDF editable text not verified) | `AutoIllustrate` / `PaperBanana` / `SciSketch` require user API key (`API_REQUIRED`) |
| Academic prose & Markdown linting | `Vale` (`config\.vale.ini` + `MaterialsScience` vocab), `LanguageCheck`, `rumdl` | Offline; never modifies domain terms (`PXRD`, `Rietveld`, `ABO3`) |
| Publication statistical plots | `SciencePlots` + `cmcrameri` (Matplotlib in `E:\Environments\projects\ai4science-xrd\.venv`) | Export SVG + PDF + 300 dpi PNG; use `['science', 'no-latex']` or TinyTeX |
| Neural architecture diagrams | `Netron` (ONNX), `TikZ/PGF` (TinyTeX `pdflatex`), `PlotNeuralNet`, `NN-SVG` | Prefer vector PDF/SVG over raster |
| Crystal structures | `VESTA` (`bin\VESTA\VESTA-win64\VESTA.exe`) + `pymatgen` | Reuse `materials-pxrd-analysis` for Bragg/Rietveld workflows |
| PDF literature parsing | `PyMuPDF` (`fitz` / `pymupdf4llm`) + `pdfplumber` | `GROBID` / `MinerU` full weights are `RESOURCE_BLOCKED` (>1 GiB cap) |
| Citation verification | `academic-refchecker --paper public.bib` (no LLM provider) (online lookup, diagnostic only) + Crossref API + `Zotero` (local) | `OpenAlex` requires free `api_key=` since Feb 2026; reuse `scientific-research-retrieval` |
| Typesetting & version diff | `Pandoc`, `Typst`, `Quarto`, `latexdiff.exe` (TinyTeX; Git Perl on PATH), `ChkTeX` (TinyTeX) | Use `ChkTeX` and `latexdiff.exe` for LaTeX sources when relevant. |

## Unified CLI Wrapper

```powershell
E:\Environments\projects\ai4science-xrd\.venv\Scripts\python.exe E:\Environments\agent_skills\scientific-writing-visualization\scripts\toolkit_cli.py status
E:\Environments\projects\ai4science-xrd\.venv\Scripts\python.exe E:\Environments\agent_skills\scientific-writing-visualization\scripts\toolkit_cli.py lint <file.md> --pdf <rendered.pdf>
E:\Environments\projects\ai4science-xrd\.venv\Scripts\python.exe E:\Environments\agent_skills\scientific-writing-visualization\scripts\toolkit_cli.py diff <v1.tex> <v2.tex> -o <diff.tex>
E:\Environments\projects\ai4science-xrd\.venv\Scripts\python.exe E:\Environments\agent_skills\scientific-writing-visualization\scripts\toolkit_cli.py check-refs <public.bib> -o <report.json>
E:\Environments\projects\ai4science-xrd\.venv\Scripts\python.exe E:\Environments\agent_skills\scientific-writing-visualization\scripts\toolkit_cli.py parse-pdf <paper.pdf> -o <out.md>
```

`lint` without `--pdf` runs Vale/rumdl and explicitly skips LanguageCheck; with an actual rendered PDF it extracts plain text and creates the HTML report. Nonzero child exits propagate. Use `--allow-long-lines` only when intentional mathematical/caption lines need it. `check-refs` uses public bibliography metadata only.

## Mandatory Guardrails
- **Zero private uploads**: Never send unpublished manuscripts, lab PXRD data, or private models to external APIs.
- **Zero paid calls**: Do not invoke `PaperBanana`, `AutoIllustrate`, or `SciSketch` LLM pipelines without explicit user authorization and key configuration.
- **CPU-first**: Keep all plotting, linting, parsing, and typesetting on CPU.
- **Registry**: See `E:\Environments\tools\scientific_toolkit\TOOL_REGISTRY.json` for exact versions, licenses, paths, and statuses of all 38 evaluated entries (34 tools plus 4 supporting packages).
- **Detailed commands**: See `references/execution.md`.

## Tested Rendering and Full Tool Matrix
- `toolkit_cli.py render manuscript.md -o paper.pdf --bibliography public.bib` uses relative staged media and a separate Typst compilation; fixes Windows drive-path errors in direct Pandoc-to-Typst with embedded images.
- PlotNeuralNet requires the TinyTeX `import` package (tiny prerequisite installed and actual architecture PDF verified).
- `status` counts the 34 original entries plus 4 supporting packages. Read `last_functional_test_20261227` per entry; only PASS denotes the tested function, PARTIAL denotes a limited function, reference indexes are not executables.
- For another installation, set `AI4SCIENCE_TOOLKIT_ROOT` and `AI4SCIENCE_PYTHON` to the local toolkit and Python. External engines and dependencies are not embedded in the skill package.
