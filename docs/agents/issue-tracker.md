# Issue tracker: GitHub

Issues, PRDs, and the `/wayfinder` map for this repo live as GitHub issues. Use the `gh`
CLI for all operations. Infer the repo from `git remote -v`.

## Wayfinding operations

- **Map**: a single issue labelled `wayfinder:map`.
- **Child ticket**: an issue linked to the map as a GitHub sub-issue. Labels:
  `wayfinder:<type>` (`research` / `prototype` / `grilling` / `task`). Claimed by assigning
  to the driving dev.
- **Blocking**: GitHub native issue dependencies (`blocked_by`). A ticket is unblocked when
  every blocker is closed.
- **Frontier**: the map's open children that are unblocked and unassigned; first in map
  order wins.
- **Resolve**: comment the answer, close the issue, append a context pointer (gist + link)
  to the map's Decisions-so-far.
