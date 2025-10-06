# Repository Guidelines

## Project Structure & Module Organization
- `main.py`: CLI entry point that wires together document parsing, LLM analysis, and file moves.
- `pdf_processor.py`: Handles PDF ingestion, OCR via Tesseract, and text cleanup before analysis.
- `document_analyzer.py`: Wraps Ollama model interaction; update `ollamaModel` here when switching tools.
- `file_organizer.py`: Applies extracted metadata to build destination paths and move/copy files.
- `test_pdf_processor.py` & `test_folder/`: Unit tests and sample fixtures; keep fixtures minimal and anonymized.
- `test_output/`: Scratch space created by tests; ensure it stays out of version control.

## Build, Test, and Development Commands
- `python -m venv venv && source venv/bin/activate`: Create and activate a local virtual environment.
- `pip install -r requirements.txt`: Install runtime and tooling dependencies.
- `python main.py <input_dir> <output_dir> [--dry-run --recursive --verbose]`: Run the full sorting pipeline.
- `python -m unittest`: Execute the current unit test suite.

## Coding Style & Naming Conventions
- Follow PEP 8: 4-space indentation, descriptive snake_case names, and module-level constants in UPPER_SNAKE_CASE.
- Keep functions focused on a single responsibility and favour pure helpers in `document_analyzer.py` and `pdf_processor.py` for reuse.
- Use f-strings for string formatting and `logging` where persistent diagnostics are required; reserve `print` for CLI messaging.

## Testing Guidelines
- Extend the `unittest` suite by adding `test_*.py` files alongside existing tests; mirror the module under test in file names.
- Use `tempfile` for filesystem interactions to avoid polluting `test_folder/` fixtures.
- Add regression tests whenever touching PDF parsing, LLM prompts, or file movement logic, and confirm `python -m unittest` passes before pushing.

## Commit & Pull Request Guidelines
- Adopt conventional commits (`chore:`, `docs:`, `fix:`, `feat:`) as seen in history; keep subject lines under 72 characters.
- Use conventional comments in reviews and code (e.g., `nit:`, `suggestion:`, `question:`) to clarify intent.
- Write PR descriptions that cover motivation, implementation summary, testing evidence, and any configuration steps (e.g., new Ollama models).
- Link related issues, attach before/after CLI output or directory trees when behaviour changes, and call out any follow-up work.

## Security & Configuration Tips
- Do not commit PDFs containing sensitive data; anonymize samples placed in `test_folder/`.
- Configure `ollama serve` locally and store model credentials outside the repo; document required environment variables in the PR if new ones are introduced.

## Agent Development Requirements
- Never abort the analysis pipeline solely because a single field fails three retries; continue, mark the field as incomplete, and surface that state in results.
- Capture existing category directories before processing, feed them into LLM prompts, and allow new categories to emerge dynamically without hardcoding enums.
- Ensure sorted filenames begin with the best extracted date (or an `unknown-date` placeholder) followed by the existing naming pattern.
- Update this guide whenever workflow rules change so contributors inherit the latest process expectations.
