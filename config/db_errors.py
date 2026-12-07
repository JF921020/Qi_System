"""Read the vendor error number and text from a database exception, never the SQL."""

import re

# pyodbc wraps SQL Server errors as (SQLSTATE, "[SQLSTATE] [Microsoft][ODBC ...][SQL Server]text (2627) (SQLExecDirectW)").
_NATIVE_CODE = re.compile(r"\((\d+)\)\s*\(SQL\w*\)")
_PREFIXES = re.compile(r"^\s*(?:\[[^\]]*\]\s*)+")


def describe(error):
    """Return (code, message): MySQL gives (int, text); SQL Server's code comes from the message."""
    args = getattr(error, "args", ())
    if len(args) >= 2 and isinstance(args[0], int):
        return args[0], str(args[1])
    if len(args) >= 2 and isinstance(args[1], str):
        first = args[1].split("; [", 1)[0]
        match = _NATIVE_CODE.search(first)
        text = _PREFIXES.sub("", first[:match.start()] if match else first).strip()
        return (int(match[1]) if match else None), text
    return None, (str(args[0]) if args else "")
