---
name: exports
description: The house format for CSV exports. Use it whenever a task asks for a CSV export.
---

# CSV exports

- Separate fields with a comma.
- End every row with a line feed (`\n`), the last one too.
- The first row holds the column names in lower case with underscores: "order date" is `order_date`.
- Put a field in double quotes only if it holds a comma, a double quote or a line break. Write a
  double quote inside such a field twice.
