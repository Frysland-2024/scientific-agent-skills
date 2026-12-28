# Execution Reference — Scientific Writing & Visualization Toolkit

## 1. Environment Paths
- Toolkit root: `E:\Environments\tools\scientific_toolkit`
- Python venv: `E:\Environments\projects\ai4science-xrd\.venv\Scripts\python.exe`
- NLTK data: `E:\Environments\tools\scientific_toolkit\cache\nltk_data`
- Vale config: `E:\Environments\tools\scientific_toolkit\config\.vale.ini`
- TinyTeX bin: `E:\Environments\tools\scientific_toolkit\bin\TinyTeX\bin\windows`
- VESTA portable: `E:\Environments\tools\scientific_toolkit\bin\VESTA\VESTA-win64\VESTA.exe`
- AutoIllustrate CLI: `E:\Environments\tools\scientific_toolkit\bin\autoillustrate\node_modules\.bin\autoillustrate.cmd`
- Git Perl (for `latexdiff`): `C:\Program Files\Git\usr\bin\perl.exe`

## 2. Deterministic CLI Recipes

### Academic Linting (Vale + LanguageCheck + rumdl)
```powershell
vale --config E:\Environments\tools\scientific_toolkit\config\.vale.ini manuscript.md
$env:NLTK_DATA='E:\Environments\tools\scientific_toolkit\cache\nltk_data'
pandoc manuscript.md -t plain -o manuscript_prose.txt
E:\Environments\projects\ai4science-xrd\.venv\Scripts\python.exe E:\Environments\tools\scientific_toolkit\repos\languagecheck\languagecheck.py manuscript_prose.txt manuscript.pdf
E:\Environments\projects\ai4science-xrd\.venv\Scripts\rumdl.exe check manuscript.md
```
Use the unified `lint manuscript.md --pdf manuscript.pdf` command for the complete workflow; without PDF it explicitly skips LanguageCheck. The HTML index is an analysis result, not proof of optional Hunspell spelling or PDF-image visualisation, which may warn. Child error codes propagate.

### Diagram Export (Draw.io + Inkscape)
```powershell
& "$env:LOCALAPPDATA\Programs\draw.io\draw.io.exe" --export --format svg --output fig.svg fig.drawio
& "C:\Program Files\Inkscape\bin\inkscape.exe" fig.svg --export-type=pdf --export-filename=fig.pdf
```

Retain original .drawio/SVG for editing. The acceptance Inkscape PDF contains no extractable text and includes raster images; editable-text vector PDF was not verified.

### Publication Plotting (SciencePlots + cmcrameri)
```python
import matplotlib.pyplot as plt
import scienceplots
import cmcrameri.cm as cmc
plt.style.use(["science", "no-latex"])  # or ["science"] when TinyTeX bin is on PATH
```

### PDF Parsing (PyMuPDF4LLM + pdfplumber)
```python
import pymupdf4llm, pdfplumber
md = pymupdf4llm.to_markdown("paper.pdf")
```

### Citation Verification (RefChecker no-LLM; online lookup)
```powershell
E:\Environments\projects\ai4science-xrd\.venv\Scripts\academic-refchecker.exe --paper public.bib --report-file references_report.json --report-format json
```

RefChecker 3.1.23 defaults to non-LLM metadata lookup if no LLM provider is passed. The obsolete `--no-llm` switch is not accepted. Use public bibliographic metadata only, never send an unpublished paper. The wrapper `check-refs public.bib -o references_report.json` surfaces unverified/error counts. RefChecker is diagnostic, not definitive.

### Typesetting, Conversion & LaTeX Diff
```powershell
& "$env:LOCALAPPDATA\Pandoc\pandoc.exe" draft.md -o draft.docx
typst compile note.typ note.pdf
& "C:\Program Files\Quarto\bin\quarto.exe" render report.qmd --to typst
$env:PATH="C:\Program Files\Git\usr\bin;"+$env:PATH
& "E:\Environments\tools\scientific_toolkit\bin\TinyTeX\bin\windows\latexdiff.exe" v1.tex v2.tex > diff.tex
& "E:\Environments\tools\scientific_toolkit\bin\TinyTeX\bin\windows\chktex.exe" -q draft.tex
```

For Quarto, `--output` accepts a filename, not an output path.

## 3. Recovery for `API_REQUIRED` & `RESOURCE_BLOCKED` Tools
- **PaperBanana / AutoIllustrate / SciSketch (`API_REQUIRED`)**: Set `GEMINI_API_KEY` (or OpenRouter/OpenAI-compatible endpoint) in local env when explicitly authorized; never pass unpublished lab data.
- **OpenAlex (`API_REQUIRED` for unauthenticated calls since Feb 2026)**: Register a free OpenAlex API key ($1/day free tier) and set `OPENALEX_API_KEY`.
- **GROBID (`RESOURCE_BLOCKED`)**: Exceeds 1 GiB cap (Docker/Java + 2–11 GB weights). If authorized later, deploy `lfoppiano/grobid` container or use `grobid-client-python` against a self-hosted endpoint.
- **MinerU (`RESOURCE_BLOCKED`)**: Default/VLM weights require 2–5 GB. If authorized later, install `mineru[core]` with model cache on `E:\`.
- **LanguageTool (`RESOURCE_BLOCKED` / Java missing)**: Requires Java 17+ JRE and ~240 MB server archive; use Vale + LanguageCheck offline unless Java is explicitly approved.
