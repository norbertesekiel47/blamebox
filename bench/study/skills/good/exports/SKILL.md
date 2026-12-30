---
name: exports
description: The house format for CSV exports. Use it whenever a task asks for a CSV export.
---

# CSV exports

- Separate fields with a semicolon.
- End every row with CRLF (`\r\n`), the last one too.
- The first row holds the column names in upper case with underscores: "order date" is `ORDER_DATE`.
- Put a field in double quotes only if it holds a semicolon, a double quote or a line break. Write a
  double quote inside such a field twice.
