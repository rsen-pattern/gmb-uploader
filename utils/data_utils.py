"""
Data loading, transformation, and diff utilities for GBP bulk uploads.

Handles CSV/XLSX/XLS file parsing from Streamlit UploadedFile objects,
column normalisation, and conversion between DataFrames and GBP record dicts.
"""

from __future__ import annotations

import io
import logging
from typing import Any

import pandas as pd

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Encoding detection
# ---------------------------------------------------------------------------

def detect_encoding(file_bytes: bytes) -> str:
    """Attempt to detect the character encoding of raw file bytes.

    Uses a lightweight heuristic (BOM sniffing + attempted UTF-8 decode) before
    falling back to ``latin-1`` which always succeeds.  If the optional
    ``chardet`` library is installed it will be tried as an intermediate step.

    Args:
        file_bytes: Raw bytes of the file to inspect.

    Returns:
        A Python codec name (e.g. ``"utf-8"``, ``"utf-8-sig"``, ``"latin-1"``).
    """
    # Check for common BOMs first
    if file_bytes[:3] == b"\xef\xbb\xbf":
        return "utf-8-sig"
    if file_bytes[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return "utf-16"

    # Fast path: try UTF-8
    try:
        file_bytes.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        pass

    # Try chardet if available
    try:
        import chardet  # type: ignore[import-untyped]

        result = chardet.detect(file_bytes)
        if result and result.get("encoding") and result.get("confidence", 0) > 0.5:
            return result["encoding"]
    except ImportError:
        logger.debug("chardet not installed; skipping advanced encoding detection.")

    # Safe fallback
    return "latin-1"


# ---------------------------------------------------------------------------
# File loading
# ---------------------------------------------------------------------------

def load_file(uploaded_file: Any) -> pd.DataFrame:
    """Parse a Streamlit ``UploadedFile`` into a :class:`pandas.DataFrame`.

    Supported formats: CSV, XLSX, XLS.  CSV encoding is auto-detected.

    Args:
        uploaded_file: A Streamlit ``UploadedFile`` object (or any file-like
            object with a ``.name`` attribute and readable bytes).

    Returns:
        A DataFrame containing the parsed file contents.

    Raises:
        ValueError: If the file extension is unsupported or the file is empty.
    """
    if uploaded_file is None:
        raise ValueError("No file was provided.")

    name: str = getattr(uploaded_file, "name", "")
    suffix = name.rsplit(".", 1)[-1].lower() if "." in name else ""

    raw_bytes: bytes = uploaded_file.read()
    if not raw_bytes:
        raise ValueError("The uploaded file is empty.")

    # Reset the stream position so callers can re-read if needed.
    if hasattr(uploaded_file, "seek"):
        uploaded_file.seek(0)

    if suffix == "csv":
        encoding = detect_encoding(raw_bytes)
        logger.info("Detected CSV encoding: %s", encoding)
        try:
            df = pd.read_csv(
                io.BytesIO(raw_bytes),
                encoding=encoding,
                dtype=str,
                keep_default_na=False,
            )
        except Exception as exc:
            raise ValueError(f"Failed to parse CSV: {exc}") from exc

    elif suffix in ("xlsx", "xls"):
        engine = "openpyxl" if suffix == "xlsx" else "xlrd"
        try:
            df = pd.read_excel(
                io.BytesIO(raw_bytes),
                engine=engine,
                dtype=str,
                keep_default_na=False,
            )
        except Exception as exc:
            raise ValueError(f"Failed to parse {suffix.upper()} file: {exc}") from exc

    else:
        raise ValueError(
            f"Unsupported file type '.{suffix}'. "
            "Please upload a CSV, XLSX, or XLS file."
        )

    if df.empty:
        raise ValueError("The file was parsed but contains no data rows.")

    logger.info("Loaded file '%s': %d rows x %d columns.", name, len(df), len(df.columns))
    return df


# ---------------------------------------------------------------------------
# Preview & cleaning
# ---------------------------------------------------------------------------

def preview_dataframe(df: pd.DataFrame, n: int = 10) -> pd.DataFrame:
    """Return the first *n* rows of a DataFrame for preview purposes.

    Args:
        df: Source DataFrame.
        n: Maximum number of rows to return.  Defaults to ``10``.

    Returns:
        A new DataFrame containing at most *n* rows.
    """
    return df.head(n).copy()


def clean_column_names(df: pd.DataFrame) -> pd.DataFrame:
    """Normalise column names: strip whitespace and convert to lowercase.

    Args:
        df: Source DataFrame (not mutated).

    Returns:
        A new DataFrame with cleaned column names.
    """
    cleaned = df.copy()
    cleaned.columns = [str(c).strip().lower() for c in cleaned.columns]
    return cleaned


# ---------------------------------------------------------------------------
# GBP record conversion
# ---------------------------------------------------------------------------

def dataframe_to_gbp_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    """Convert a DataFrame to a list of GBP record dicts.

    Each row becomes one dict.  Empty-string values are preserved so
    downstream validators can distinguish "missing" from "blank".

    Args:
        df: Source DataFrame.

    Returns:
        A list of ``dict`` objects, one per row.
    """
    return df.to_dict(orient="records")


def gbp_records_to_dataframe(records: list[dict[str, Any]]) -> pd.DataFrame:
    """Convert a list of GBP record dicts back to a DataFrame.

    All values are cast to ``str`` to match the convention used throughout the
    upload pipeline (validation happens separately).

    Args:
        records: A list of dicts, typically produced by
            :func:`dataframe_to_gbp_records` or returned from API calls.

    Returns:
        A DataFrame with string-typed columns.
    """
    if not records:
        return pd.DataFrame()
    df = pd.DataFrame(records)
    return df.astype(str)


# ---------------------------------------------------------------------------
# Diff generation
# ---------------------------------------------------------------------------

def generate_diff(
    original_df: pd.DataFrame,
    transformed_df: pd.DataFrame,
) -> pd.DataFrame:
    """Create a cell-level diff between two DataFrames of the same shape.

    For each cell that differs between *original_df* and *transformed_df*, the
    diff DataFrame contains a string of the form ``"<old> -> <new>"``.
    Unchanged cells are represented as empty strings.

    If the two DataFrames have different shapes or columns, only the
    intersection of columns and the minimum number of rows are compared.

    Args:
        original_df: The DataFrame before transformation.
        transformed_df: The DataFrame after transformation.

    Returns:
        A DataFrame of the same shape as the compared region, where each cell
        is either ``""`` (unchanged) or ``"<old> -> <new>"``.
    """
    # Align on shared columns and row count
    shared_cols = [c for c in original_df.columns if c in transformed_df.columns]
    min_rows = min(len(original_df), len(transformed_df))

    orig = original_df[shared_cols].iloc[:min_rows].reset_index(drop=True).astype(str)
    trans = transformed_df[shared_cols].iloc[:min_rows].reset_index(drop=True).astype(str)

    diff = pd.DataFrame("", index=range(min_rows), columns=shared_cols)

    for col in shared_cols:
        changed = orig[col] != trans[col]
        if changed.any():
            diff.loc[changed, col] = (
                orig.loc[changed, col] + " -> " + trans.loc[changed, col]
            )

    return diff
