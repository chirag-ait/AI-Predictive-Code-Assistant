# Automatic analysis fix (v6.2)

The editor's changed-line counter now normalizes real CRLF/LF line endings and splits on actual newline characters. The prior v6.1 source was still splitting on the literal backslash+n sequence, so edits were not reaching the five-line threshold.

How to test:
1. Sign in.
2. Upload/open a project.
3. Select an actual file from the Project Files tree (not the demo preview).
4. Add or modify at least five lines.
5. Pause typing for about 1.4 seconds.
6. The footer should show the change count, then "Saving edits and analysing…", then "Auto-analysis complete".

The editor still requires a project file because the backend analysis endpoint analyses uploaded projects. It does not automatically analyse the demo-only sample editor.
