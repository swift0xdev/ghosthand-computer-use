# Contributing to GhostHand

Thank you for contributing to `ghosthand-computer-use`!

## Local Setup (Windows 10 / 11)
```powershell
uv sync --extra dev
uv run pytest -v
uv run ghosthand eval --markdown
cd packages\cli
npm install
npm run build
```

## Guidelines
- Keep all Win32 `ctypes` bindings 64-bit safe with explicit `argtypes` and `restype`.
- Run all COM `IUIAutomation` calls inside `UIAComWorker`'s dedicated STA thread.
- Never write logs or debug output to `stdout` during `stdio` MCP execution — route diagnostics to `stderr`.
- Add unit tests for every new tool, driver, or policy rule, and keep `uv run pytest -v` and `uv run ghosthand eval` at 100% pass.
