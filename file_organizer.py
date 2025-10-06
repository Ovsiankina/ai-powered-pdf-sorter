import os
import re
import shutil
from datetime import datetime


def _sanitize_component(value, fallback):
    candidate = (value or "").strip()
    if not candidate:
        candidate = fallback
    candidate = candidate.replace(os.sep, " ").replace("/", " ").replace("\\", " ")
    candidate = re.sub(r"\s+", " ", candidate).strip()
    return candidate or fallback


def organize_file(file_path, output_directory, doc_info):
    """Organize the file based on extracted document information."""
    try:
        subject = _sanitize_component(doc_info.get("subject"), "untitled")
        doc_type = _sanitize_component(doc_info.get("type"), "uncategorized")
        emitter = _sanitize_component(doc_info.get("emitter"), "unknown-emitter")
        recipient = _sanitize_component(doc_info.get("recipient"), "unknown-recipient")

        raw_date = doc_info.get("date")
        date_prefix = "unknown-date"
        period_segment = "unsorted"
        if raw_date:
            try:
                parsed_date = datetime.strptime(raw_date, "%Y-%m-%d")
                date_prefix = parsed_date.strftime("%Y-%m-%d")
                period_segment = parsed_date.strftime("%Y-%m")
            except ValueError:
                pass

        destination_dir = os.path.join(output_directory, doc_type, period_segment)
        os.makedirs(destination_dir, exist_ok=True)

        original_name = os.path.basename(file_path)
        name_without_prefix = re.sub(
            r"^\d{4}-\d{2}-\d{2}\s*-\s*", "", original_name, flags=re.IGNORECASE
        )
        new_file_name = (
            f"{date_prefix} - {subject} - {emitter} - {recipient} - {name_without_prefix}"
        )
        new_file_path = os.path.join(destination_dir, new_file_name)

        shutil.move(file_path, new_file_path)

        return new_file_path
    except Exception as exc:
        print(f"Error organizing file {file_path}: {exc}")
        return None
