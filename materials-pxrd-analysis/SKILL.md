---
name: materials-pxrd-analysis
description: Unified crystal structure analysis, pymatgen computation, and powder X-ray diffraction (PXRD) workflow using executable Python scripts and local crystallographic software (pymatgen, GSAS-II, FullProf, TREOR90, and optional Windows GUIs Chekcell/PowderCell). Use when validating or converting CIF/POSCAR/XYZ/VASP/Q-Chem files, checking symmetry sensitivity, building local phase diagrams, planning Materials Project queries, simulating Bragg peaks or exploratory PXRD profiles, extracting experimental peaks, blindly indexing unknown unit cells, screening single- or multi-phase candidates, or running staged Le Bail or Rietveld fitting.
metadata:
  version: 1.0.0
license: MIT
---
# Materials & PXRD Analysis

Unified crystallography and materials computation skill consolidating `pxrd-analysis-skill` and `pymatgen`.

## Local Assets & Python Environment

- **Managed Python**: `E:\Environments\projects\ai4science-xrd\.venv\Scripts\python.exe` (Python 3.11.9 with pinned `pymatgen`, `numpy`, `scipy`, `matplotlib`).
- **PXRD CLI suite**: `E:\Environments\agent_skills\pxrd-analysis-skill\scripts\` (`check_environment.py`, `simulate_pattern.py`, `analyze_peaks.py`, `index_cell.py`, `screen_phases.py`, `run_gsas2_fit.py`, `run_fullprof.py`) and `references\execution.md`, `references\gui_workflows.md`.
- **Pymatgen CLI suite & guides**: `E:\Environments\agent_skills\ai4science_migrated\pymatgen\scripts\` (`composition_structure_validator.py`, `structure_analyzer.py`, `symmetry_sensitivity_report.py`, `io_conversion_plan.py`, `structure_converter.py`, `phase_diagram_generator.py`, `mp_query.py`, `artifact_manifest.py`) and `references\` (`core_classes.md`, `io_formats.md`, `analysis_modules.md`, `transformations_workflows.md`, `materials_project_api.md`).

## Quick Routing

| Task | Primary Local Script | Key Constraints |
|---|---|---|
| Preflight PXRD tools check | `pxrd-analysis-skill\scripts\check_environment.py` | Verifies `pymatgen`, GSAS-II, FullProf (`fp2k`), `treor90`, and Windows GUIs before choosing a route. |
| CIF/composition validation & parser warnings | `pymatgen\scripts\composition_structure_validator.py` / `structure_analyzer.py` | Preserve occupancy, disorder, oxidation-state, and `CifParser.warnings`; never silently accept fixes. |
| Symmetry tolerance sweep | `pymatgen\scripts\symmetry_sensitivity_report.py` | Report both `symprec` (Angstrom) and `angle_tolerance` (deg); note MP uses `0.1` vs. pymatgen default `0.01`. |
| Format conversion (CIF/POSCAR/XYZ/JSON) | `io_conversion_plan.py` -> `structure_converter.py` | Plan representation loss first; always write to a new path and round-trip verify. |
| Local phase diagram | `pymatgen\scripts\phase_diagram_generator.py` | Compatible total energies and correction schemes only; on-hull is not experimental stability. |
| Materials Project query | `pymatgen\scripts\mp_query.py` | Dry-run by default; requires explicit `--execute` and env-only `MP_API_KEY`. |
| Forward PXRD simulation | `pxrd-analysis-skill\scripts\simulate_pattern.py` | Distinguish `ideal` Bragg sticks, `exploratory` uncalibrated profiles, and calibrated models. |
| Experimental peak extraction | `pxrd-analysis-skill\scripts\analyze_peaks.py` | Confirm x-axis units (`2theta`, `d`, `q_inv_a`, `q_inv_nm`) and wavelength; operate only on working copies. |
| Blind unit-cell indexing | `pxrd-analysis-skill\scripts\index_cell.py` | Freeze peak list and bounds *before* running (`gsas2`/`treor90`); compare against CIF only afterward (`--post-compare-cif`). |
| Single- / multi-phase screening | `pxrd-analysis-skill\scripts\screen_phases.py` | Same wavelength/range/tolerance; retain ambiguity when lines overlap or extinctions tie. |
| Le Bail / Rietveld fitting | `run_gsas2_fit.py` or `run_fullprof.py` | Isolated working dirs; verify native convergence, physical bounds, and difference curves; roll back diverged stages. |

## Non-Negotiable Scientific Rules

- **Wavelength & Units**: Never assume Cu K-alpha when wavelength is unreported; label any illustrative assumption explicitly. Never apply angle-domain Bragg conversion to Q/TOF without explicit conversion (`d = 2*pi/Q`).
- **Doublet Handling**: `CuKa` is a single weighted wavelength. For K-alpha1/K-alpha2 doublets (`--doublet cu`), weight unscaled sticks (`scaled=False`) before normalizing; never add K-alpha2 to monochromated/stripped data.
- **Le Bail vs. Rietveld**: Le Bail refines cell/profile only (never validates atomic coordinates or gives mass fractions). Never convert raw peak heights or Le Bail intensities into weight fractions.
- **Provenance & Safety**: Preserve input files untouched, never use pickle on untrusted files, never redistribute VASP POTCARs, and report only what actually ran with exact metrics (`Rp`, `Rwp`, `Rexp`, `chi2`/`GOF`), remaining ambiguities, and the next discriminating measurement.
