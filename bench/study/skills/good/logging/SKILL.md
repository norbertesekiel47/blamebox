---
name: logging
description: The house format for log lines. Use it whenever a task asks for a log line.
---

# Log lines

One line per event, in this form:

`LEVEL | component | message`

- The level is upper case and padded with spaces to 5 characters: `INFO  | billing | started`.
- The component is lower case.
- No timestamp. The collector adds it.
