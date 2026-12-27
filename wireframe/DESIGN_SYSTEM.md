# AnvilGit — Design System & Anti-Clone UI Specification

## 1. Visual Persona: "Forged Graphite & Signal Cobalt" (Crisp Daylight Paper)
AnvilGit looks like a precision aerospace/compiler workbench — NOT a dark neon dashboard, NOT a GitHub clone, and NOT a generic SaaS template. Crisp daylight paper surfaces maximize readability for high-density diffs, DAG graphs, and audit traces across long engineering reviews.

### Color Palette Tokens
| Token | Hex | Role |
|---|---|---|
| `--bg-canvas` | `#F8F9FB` | Global application canvas & workbench gutter |
| `--bg-surface` | `#FFFFFF` | Active code diff editors, cards, drawers, inspector panes |
| `--bg-band` | `#F1F3F7` | Top omni-ribbon, table headers, split pane bars, subtle strips |
| `--bg-code-muted` | `#F4F6FA` | Inline code chips, command bars, diff context lines |
| `--border-subtle` | `#E2E6EE` | 1px crisp structural hairlines separating panes (no heavy shadows) |
| `--border-strong` | `#C8D0DF` | Focused split dividers, active tab edges, interactive borders |
| `--ink-primary` | `#111827` | Headings, file paths, commit titles, active labels |
| `--ink-secondary` | `#4B5563` | Secondary metadata, timestamps, descriptions |
| `--ink-muted` | `#6B7280` | Line numbers, SHA prefixes, subtle captions |
| `--accent-cobalt` | `#1D4ED8` | Primary CTA, active tab indicator, selected stack node, focus ring |
| `--accent-cobalt-soft` | `#EFF6FF` | Selected row tint, active queue badge background |
| `--status-teal` | `#0F766E` | Verified Eval PASS, clean merge gate, healthy runner |
| `--status-teal-soft` | `#F0FDFA` | Pass pill background, added diff line accent |
| `--status-amber` | `#B45309` | Gate warning, high collateral radius, bisecting batch |
| `--status-amber-soft` | `#FFFBEB` | Warning pill background, pending review highlight |
| `--status-crimson` | `#BE123C` | Assertion tampering detected, secret leak, SSRF block, CI fail |
| `--status-crimson-soft` | `#FFF1F2` | Tamper alert banner, removed diff line highlight |

### Typography Pairing (Zero External CDNs)
- **UI Sans**: `"Plus Jakarta Sans", "Segoe UI", -apple-system, BlinkMacSystemFont, sans-serif`
- **Code / Diff / SHA / Logs**: `"JetBrains Mono", "Cascadia Code", "Consolas", "SFMono-Regular", monospace`
- **Scale**:
  - Top Omni-Ribbon labels: `12px` / `600` weight
  - Workbench pane titles: `13px` / `700` weight, tight tracking `-0.01em`
  - Body / metadata rows: `12.5px` / `400–500` weight
  - Code diffs & logs: `12px` / `1.55` line-height, `tabular-nums` on ALL line numbers, SHAs, scores, latencies, counts

### Spacing, Radius & Elevation
- **Density**: High-information IDE density (`4px` base grid; compact `28–34px` list rows; crisp `1px solid #E2E6EE` dividers)
- **Border Radius**: `4px` code chips & badges, `6px` inputs & buttons, `8px` cards & modal panels
- **Elevation**: Flat architectural paper; shadows strictly reserved for floating `⌘K` palette & slide-over Trail Gate Drawer (`0 12px 32px rgba(17, 24, 39, 0.08)`)

## 2. Anti-Clone Navigation Topology ("Command-First Split IDE Forge")
**Strict structural invariants:**
- **NO `220px` left navigation sidebar**
- **ZERO `<aside>` HTML elements anywhere in wireframes or production React views**
- **NO external CDN URLs** (zero Google Fonts, zero jsDelivr, zero unpkg, zero Tailwind CDN)

### Exact 4-Zone Shell Layout
1. **Top Global Omni-Ribbon (`40px` fixed height, `#F1F3F7` band + `1px` bottom border)**:
   - Left: AnvilGit mark + Workspace / Repository selector dropdown (`org/repo`) + active branch/stack pill
   - Center: Segmented View Mode Tabs (`Trails` · `Queue & Stacks` · `Code & Memory` · `CI & Registry` · `MCP & Security`)
   - Right: `⌘K` Command Palette trigger + Live Agent Swarm Status Pill (`3 agents pushing`) + User/RBAC badge
2. **Dual-Column Resizable Split Workbench (main flexible viewport)**:
   - Left Split Pane (`30–36%` width, `div`/`section` role): Filterable queue/tree/stack DAG/pipeline list with keyboard navigation (`j`/`k`, `Enter`)
   - Right Split Pane (`64–70%` width): High-density diff viewer, interactive DAG inspector, commit memory timeline, or MCP tool playground
3. **Bottom Collapsible Agent Terminal / CI Logs & MCP Inspector Dock (`160–220px` expanded, `30px` collapsed strip)**:
   - Tabs: `CI Stream` · `MCP Trace` · `Git Smart HTTP` · `Audit Chain`
4. **Right Slide-Over Trail Gate Drawer (`380px` overlay when opened)**:
   - Eval rubric breakdown, assertion-tamper evidence hunks, collateral scope diff, approval/waiver override controls, one-click `Enqueue Merge` action

## 3. Interaction & Accessibility Bar
- **Keyboard First**: `⌘K` / `Ctrl+K` command search, `j/k` list traversal, `]`/`[` jump tamper hunk, `g t` (Trails), `g q` (Queue), `g c` (Code), `g p` (Pipelines), `g m` (MCP), `Escape` closes drawers.
- **Interactive States**: Every control specifies `default`, `hover`, `focus-visible` (`2px solid #1D4ED8`), `selected`, `loading` (skeleton/shimmer), `empty` (actionable command snippet), and `error` (exact HTTP status + actionable retry).
- **Responsive Mobile (`390px`)**: Split workbench collapses cleanly to single-pane tab toggle (List ⇄ Inspector) with zero horizontal overflow.
- **WCAG Contrast**: Every primary text pair exceeds `7:1` (`#111827` on `#FFFFFF` = `17.4:1`); status pills pair dark ink (`#0F766E`, `#B45309`, `#BE123C`) on soft tints (`>= 4.5:1`).
