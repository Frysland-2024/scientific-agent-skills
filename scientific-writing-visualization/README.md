# Scientific Writing & Visualization Skill (v1.0.2)

Unified local skill and deterministic CLI wrapper for the scientific writing, visualization, literature parsing, citation checking, and academic typesetting toolchain deployed under `E:\Environments\tools\scientific_toolkit\`.

## Directory Layout
- `SKILL.md`: Agent skill entrypoint and tool routing table.
- `references/execution.md`: Exact binary paths, environment setup, CLI recipes, and recovery guides for `API_REQUIRED` / `RESOURCE_BLOCKED` tools.
- `scripts/toolkit_cli.py`: Lightweight CPU-only CLI dispatcher (`status`, `lint`, `diff`, `check-refs`, `parse-pdf`, `render`).
- `examples/minimal_example.py`: Reproducible synthetic plot + Markdown lint example (zero private data).
- Registry of record: `E:\Environments\tools\scientific_toolkit\TOOL_REGISTRY.json`.

## Reused Infrastructure
- Python environment: `E:\Environments\projects\ai4science-xrd\.venv` (Python 3.11)
- Reference manager: `C:\Program Files\Zotero\zotero.exe`
- Perl runtime (for `latexdiff.exe`): `C:\Program Files\Git\usr\bin\perl.exe`
- Companion skills: `scientific-research-retrieval`, `materials-pxrd-analysis`
