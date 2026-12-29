# Live analysis and risk percentage update

## What changed
- The editor now counts changed lines against the last automatically analysed snapshot.
- Once 5 or more lines have changed, it waits 1.4 seconds after typing pauses.
- It saves the active project file to the backend, then runs the existing project-wide analysis endpoint.
- Each finding row now shows its risk percentage, and the selected finding keeps its detailed percentage bar.
- The backend has a safe file-save endpoint that only writes an existing file inside the selected project folder.

## Important behaviour
- Automatic analysis works for an uploaded project file selected from the project tree.
- It does not run for the demo-only sample editor because that code is not stored as a project file.
- The risk percentage is a heuristic prioritisation score, not a calibrated probability that a bug will occur.
- Batch pattern analysis remains 8-line batches; Python AST checks still inspect the complete file.

## Start
From the project root, use the existing launch scripts or:
1. Backend: `cd backend` then `uvicorn main:app --reload`
2. Frontend: in another terminal, `npm run dev`

The backend requirements remain in `backend/requirements.txt`.
