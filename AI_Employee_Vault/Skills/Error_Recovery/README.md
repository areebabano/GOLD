# Error Recovery — Gold Tier

Centralised error classification, retry logic, and recovery strategies for the AI Employee vault pipeline.

## Error Strategies

| Error Type | Strategy | Action |
|-----------|----------|--------|
| TRANSIENT | retry | Exponential backoff (5s, 15s, 45s) |
| AUTH_ERROR | pause | Stop process + alert in /Errors/Review |
| LOGIC_ERROR | review | Move file to /Errors/Review |
| DATA_ERROR | quarantine | Move file to /Errors/Quarantine |
| SYSTEM_ERROR | restart | PM2 restart of affected process |

## Usage

```python
from error_handler import ErrorHandler

handler = ErrorHandler()

# Classify and handle
handler.handle("TRANSIENT", context="SMTP timeout", file_path=Path("email.md"))
handler.handle("DATA_ERROR", context="Malformed frontmatter", file_path=Path("bad.md"))

# Retry with exponential backoff
result = handler.with_retry(lambda: send_email(), max_attempts=3)
```

## Requirements

```
python-dotenv>=1.0.0
```
