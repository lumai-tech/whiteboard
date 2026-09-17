# CLAUDE.md

Read `docs/ARCHITECTURE.md` first for orientation (the Architecture
Handbook — the canonical map; it supersedes the retired `CURRENT-STATE.md` and
`repo-map.md`). Use `AGENTS.md` for execution rules.

Claude-specific note: for visible UI/CSS work, load the repo skills before
editing:

- `.agents/skills/whiteboard-ui/SKILL.md`
- `.agents/skills/whiteboard-design-system/SKILL.md`

`whiteboard-ui` targets the active React/TypeScript UI under `ui/`. Some skill
text and design-system examples still reference the deleted Dash `app/` tree;
use current `ui/src/` components, `wb-*` classes and `styles.css` as implementation
evidence. The shared Precision Light and evidence-status principles still apply.
