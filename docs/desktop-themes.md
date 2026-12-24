# Desktop themes and palette promotion

Type: guide, data model, protocol; document types 1.

This reference describes the currently unversioned palette consumed by
[noctalia-glass-sync](../bin/noctalia-glass-sync), its publication protocol and
application readers. [Setup](setup.md) covers installation;
[development](development.md) covers source verification. No schema-version field
is currently required. Changing this contract requires updating its producers,
validators and readers together.

## Producers and ownership

Noctalia v5 renders [templates.toml](../noctalia/templates.toml) on palette changes.
Built-in entries cover GTK3/4, Qt, niri, Ghostty, kitty and btop; community entries
cover zathura, bat and yazi. User templates cover fzf, fastfetch, Glow, Neovim,
Claude, Codex, lsd and Prism. The registry names each source and output;
Prism still owns its external input, linked by setup from the registered
checkout. Generated output lives in per-host state.

The Neovim template writes a candidate JSON palette and invokes the promoter.
The base defaults to `~/.cache/noctalia`; `NOCTALIA_GLASS_DIR` overrides that
base. The candidate is nvim-palette.candidate.json there and generations live
in its `nvim-glass` subdirectory. Application readers must resolve the same
publication location; overriding the promoter alone does not relocate readers.

Prism's entire config directory links to the host's tracked directory under
[prism](../prism/), including values and contexts. Saved profiles and wallpaper
deltas are tracked host input; active and scratch layers are runtime state.
Prism's niri sink renders prism.kdl and reloads the compositor. The open terminal
windows show material changes; sliders commit on release.

The Noctalia wallpaper hook passes `NOCTALIA_WALLPAPER_PATH` to
`prism context wallpaper`, then calls `walictl observe`. Untuned wallpapers have an
empty overlay; tuned ones restore their delta. Panel edits enter scratch and are
folded into the departing wallpaper's delta. Repeated connector notifications are
idempotent. Noctalia's timed automation is off; `wali-rotate.timer` runs
`walictl next`. Wali, Prism and Resource Pressure Alert own their v5 plugin code.

## Palette data model

The root is a JSON object. The keys below are required strings in `#RRGGBB` form and
carry the Material role of the same name. OpenCode's full mapping is `OPENCODE_MAP` in
the promoter; Neovim's is [derive.lua](../nvim/lua/user/noctalia/derive.lua), where the
`material` mood uses the secondary and tertiary roles and every other mood derives
those accents from `primary`.

| Key | Colors |
| --- | --- |
| `primary` | main accent: Neovim's blue; OpenCode's active borders, links and functions |
| `primary_fixed_dim` | softer primary: Neovim types and special symbols; OpenCode info text, numbers and strong text |
| `on_primary` | text on an OpenCode list selection |
| `secondary`, `secondary_fixed_dim` | second accent and its softer form: OpenCode types and link text; strings, success and added lines. Neovim green and teal in the `material` mood |
| `tertiary`, `tertiary_fixed_dim` | third accent and its softer form: OpenCode headings and keywords; warnings, operators and emphasis. Neovim orange and magenta, yellow and purple in the `material` mood |
| `error` | Neovim's red; OpenCode errors, removed lines and variables |
| `error_container` | Neovim error diagnostics, and the red blended into deleted diff lines |
| `surface` | the background Neovim blends its tints against, and barbar's current tab; `glass.float` must differ from it |
| `on_surface` | body text |
| `on_surface_variant` | secondary text: Neovim's statusline and sidebar; OpenCode muted text, punctuation and diff context |
| `outline` | comments; OpenCode borders, line numbers and block quotes. `glass.raised` must differ from it |
| `outline_variant` | fainter than outline: Neovim quickfix line numbers and, dimmed, inactive tab text; OpenCode subtle borders and rules. The template also gives it to `glass.raised` |
| `on_background`, `surface_variant` | required, but no current reader paints them |

The required `glass` object holds the following colors. Color comparisons are
case-insensitive. The seven registered tones must be pairwise distinct; duplication would give
different surfaces the same compositor treatment. Additional specific collisions
are forbidden as listed below.

| Field | Colors | Constraint | Opacity |
| --- | --- | --- | ---: |
| chrome | Neovim statusline and sidebars, and in barbar's tab bar the visible tabs other than the current one and the tab-page counter; OpenCode's main background | hex color; registered | 0.35 |
| cursorline | Neovim cursor line and lualine's mode badge and, blended toward surface, barbar's inactive tabs and empty bar; OpenCode elements such as the input | hex color; registered | 0.30 |
| tab_off | Neovim color column; OpenCode panels | hex color; registered | 0.30 |
| raised | surfaces above chrome: lualine's second section, folds and the scrollbar; OpenCode menus. Also Neovim line numbers, as text | hex color; registered; differs from outline | 0.40 |
| diff_added | background of added lines in Claude, Codex and OpenCode | fixed `#022800` | 0.55 |
| diff_removed | background of removed lines in the same programs | fixed `#3d0100` | 0.55 |
| selection | kitty's selection background, and the selection Claude paints itself | hex color; registered | 0.55 |
| tab_on | checked alias that colors nothing on its own; barbar's current tab uses surface | equals chrome | alias |
| tab_fill | checked alias that colors nothing on its own; barbar's empty bar uses cursorline | equals tab_off | alias |
| selection_fg | kitty's selected text | hex color for selected foreground | opaque foreground |
| float | Neovim floating windows, their borders and popup menus, kept solid | hex color; not a registered tone or root surface | opaque background |

Opacity is emitted on kitty transparent-background entries, not embedded in the
input color strings.
The promoter validates the full contract before generating output, including
`raised != outline`; reader validation and fallback are not substitutes for this
gate. Extra input keys do not replace required fields. The Neovim template and
committed default palette keep seven values distinct even when source colors
would otherwise coincide.

## Publication protocol

Participants are Noctalia/template producer, `noctalia-glass-sync`, the filesystem
and application readers. Generation directory names are internal publication IDs.

1. Read and validate the candidate. Reject missing, malformed or colliding fields
   before touching the active generation.
2. Stage a fresh version directory containing the original palette bytes,
   generated kitty configuration and generated OpenCode theme. Derive output from
   this one validated palette.
3. Publish `current` by atomically renaming a temporary symlink in the same
   directory. **This rename is the commit point.** Readers then resolve all three
   files through the same generation.
4. Consume the candidate and prune old generations, then notify eligible readers.
   `--no-signal` omits notification; it is not a dry run and still promotes files.

Neovim reads the promoted palette through its Lua reader and reloads on USR1.
A missing palette uses the committed default with one warning; malformed or
unreadable content is an error, not a quiet fallback. Kitty includes the promoted
configuration when present and otherwise retains its committed theme fallback.
OpenCode gets the generated theme file; its mapping is defined by `OPENCODE_MAP`
in the promoter, not by the retired design's version assumptions.

The promoter signals exact-name kitty and nvim processes with USR1. OpenCode USR2
is restricted to processes whose `/proc` name is `opencode`, whose real UID
matches the caller and which actually catch USR2; v2 serve processes without that
handler are skipped. These notifications are live host actions.

### Failure

Before the commit point, failure cleans the incomplete staged generation and
leaves the previous `current` active. Correct the candidate and retry; do not edit
published files in place. After the commit point, cleanup or notification can
fail while the new generation remains valid and active. Inspect `current` and
its three files before retrying or rolling back; a notification error is not
proof that promotion failed. Reload the affected reader deliberately after
reconciling state. Copy a known-good generation outside the pruned version directory before a
promotion if rollback is needed, and
publish a replacement link atomically rather than mixing files from generations.

For verification, use `bin/noctalia-glass-check` and relevant focused tests.
Source checks do not prove that the live compositor supports the material node,
that all readers received a signal, or that a host has rendered its first palette.
