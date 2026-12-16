# Security Policy

GhostHand executes real Windows GUI input on the local host. Security controls are enabled by default:

1. **Sensitive Application Blocklist:** Blocks automation targeting password managers (`1password.exe`, `bitwarden.exe`, `keepass.exe`, `keepassxc.exe`, `lastpass.exe`, `dashlane.exe`), UAC (`consent.exe`), `credentialuibroker.exe`, `lockapp.exe`, and `logonui.exe`.
2. **Visual Password Field Redaction:** Automatically masks `IsPassword` and credential inputs with `[REDACTED]` in screenshots before sending images to external LLM providers.
3. **Audit Log Secret Scrubbing:** Redacts API tokens (`sk-...`, `ghp_...`, `AKIA...`, `Bearer ...`) and inline passwords before writing `.jsonl` session traces.
4. **Destructive Shortcut Guard:** Blocks `Alt+F4`, `Win+L`, `Ctrl+Alt+Del`, and `Win+R` by default.
5. **Process / HWND / Region Scoping:** Lock automation to specific applications or screen regions via `set_policy_scope` or `~/.ghosthand/config.json`.
6. **Emergency Kill-Switch & Human Guardian:** `Ctrl+Alt+Shift+K` halts all execution instantly; optional `HumanTakeoverGuardian` yields control whenever physical mouse/keyboard input is detected.

To report a vulnerability, open a private security advisory on GitHub rather than a public issue.
