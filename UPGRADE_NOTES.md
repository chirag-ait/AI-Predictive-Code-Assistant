# Predictive Code Assistant v4 Upgrade Notes

## Included upgrades
- Added an auxiliary ML severity classifier: TF-IDF character n-grams + Logistic Regression.
- The classifier trains on severity-labelled examples from `backend/database/code_datasets.db`.
- Generic CodeXGLUE 0/1 relevance labels are excluded because they are not bug-risk labels.
- Current included dataset has 100 severity-labelled training examples: 50 critical, 40 high, 10 medium.
- The ML model estimates severity for findings already detected by static rules; it is not a standalone bug detector.
- Text-pattern checks run in 8-line batches. Python AST checks still parse each complete file to preserve multi-line context.
- Project scanning now includes supported frontend files such as `.js`, `.jsx`, `.ts`, `.tsx`, plus backend and configuration files.
- Findings can include possible related files based on shared identifiers across the project.
- Findings receive a 1–99 estimated risk score and are sorted using this score.
- Risk scores are heuristic prioritisation values, not calibrated probabilities that a bug will occur.

## Install
Backend:
```powershell
cd backend
.env\Scripts\Activate.ps1
python -m pip install -r requirements.txt
uvicorn main:app --reload
```

If you do not already have a virtual environment, create it first:
```powershell
py -m venv venv
.env\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Frontend:
```powershell
npm install
npm run dev
```

## Verification
Run:
```powershell
cd backend
python -m unittest discover -s tests -v
```

The included test suite has 9 regression tests. The current test environment passed all 9.

## Important limitations
- The ML model is trained from a small set of 100 severity-labelled records. No held-out accuracy, precision, recall or F1 benchmark is claimed.
- The model estimates severity only after a static rule finds a candidate issue.
- Python receives AST analysis. Other supported languages currently receive selected text-pattern checks and cross-file context, not full language-specific semantic analysis.
- 8-line batching is used during a project analysis run; this is not automatic live prediction after each keystroke.
- Shared-identifier file links are possible context hints, not guaranteed dependencies.
- Uploaded project code is never executed by the analyzer.
