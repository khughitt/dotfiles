# Asset manifest

Type: data model, guide; document types 1. This covers the files `bin/asset-catalog`
reads and writes at the root of a 3D asset tree: the published manifest `assets.json`
(version 1), the full catalog `catalog.json` (version 1, no reader contract) and the
hand-written `sources.toml` (currently unversioned), plus the commands that build and
check them. Manifest version 1 replaces the unreleased draft in mindful's SP56 §5,
which no reader or writer implemented; its additions, required `encodings` included,
are therefore not a version change. The tool is run by its path in this checkout; no
launcher is installed for it.

## The tree

The tool catalogues a tree in place: nothing is moved, renamed, converted or
unpacked. Four root names are reserved and never catalogued: `sources.toml` (the only
hand-edited file), `catalog.json`, `assets.json` and `README.md`. Names starting with
`.` and symlinks are skipped at every depth; writes go through `.asset-catalog-<name>.tmp`
and an atomic rename.

Files group into assets. A **set** is the maps in one directory sharing a base name,
recognised by a role suffix after `_` (`_basecolor`, `_COLOR`, `_Base Color`,
`_NormalGL`, `_Ambient_Occlusion`, `_DISPa`, …; the full table is `ROLE_SUFFIXES` in
the script). A trailing `_A`/`_B` after the role is a variant: each letter is its own
set, sharing the base's unlettered maps. A `textures/` subdirectory belongs to its
parent's set (Poly Haven layout), and a file below a set's directory belongs to the
nearest enclosing set unless it sits in a cube directory. A **cube** is a directory with exactly six images named `posx` … `negz`;
every other file in it, an archive included, is a supporting member. Under
`textures/2d/` and `env/` no set forms: each image there is an **image** even when
its name carries a role suffix, unless it is a cube face. A `.zip` or `.7z` outside a
set or cube is an **archive**. Everything else is listed as uncatalogued. DirectX
normals (`_NormalDX`) are kept as members but never published, since the manifest
records no normal-map convention and readers assume glTF's.

Within one set directory:

- **Orphan bases fold.** When exactly one base name in the directory has an albedo,
  every other base's maps join it (`Grass_003_COLOR` takes `Grass_0034_ROUGH` and
  `Grass_004_OCC`), each filling a role the albedo base lacks; a map whose role is
  already filled becomes a supporting member. With no albedo base, or more than one,
  each base stays its own set.
- **Duplicate roles tie-break.** When a set has two files for one role, the one
  published is first by extension (`.png`, `.jpg`, `.jpeg`, `.tif`, `.tiff`, `.exr`,
  `.hdr`, `.webp`), then the one without a copy token (`(1)`), then by path; the
  others are supporting members.
- **Other files attach.** A file with no role suffix joins the set whose name is the
  longest prefix of its stem, case-insensitively, or the first set by name when none
  is.

## `assets.json`: the manifest

```ts
interface AssetManifest {
  version: 1;
  assets: {
    id: string;              // 16 hex, content-derived (below)
    kind: "texture" | "environment" | "skybox" | "model";
    path: string;            // relative to the manifest: albedo, the single file, or the cube map's directory
    tags: string[];          // sorted, unique; every tag names a material family
    maps?: Partial<Record<"albedo"|"normal"|"roughness"|"height"|"ao"|"metallic"|"opacity"|"emissive"|"specular"|"arm", string>>;
    faces?: Record<"posx"|"negx"|"posy"|"negy"|"posz"|"negz", string>;  // every cube, whatever its kind
    encodings: Record<string, "srgb" | "linear">;  // one per key of maps or faces, or { file } for a non-texture image
    source: string;          // URL or "self"
    license: string;         // SPDX id or "private"
    attribution?: string;
    also?: string[];         // manifest paths of other locations with identical content
  }[];
}
```

Entries are sorted by `id`; keys are sorted and the file is UTF-8 JSON with two-space
indent. For sets and cubes the shape decides the keys, for an image the kind does: a
set publishes `maps`, a cube `faces` (a cube under `textures/` is kind `texture` with
`faces`), and an image of kind
`texture` publishes `maps: {albedo: path}` and `encodings: {albedo: …}`, while an
image of any other kind publishes `encodings: {file: …}`.

**Reader rules.** Readers ignore unknown fields, unknown map roles and kinds they do
not consume. They reject malformed JSON, a missing required field, or a `path` that
escapes the manifest's directory. Adding a required field or changing a meaning is
version 2.

**Ids.** `id` is the first 16 hex characters of SHA-256 over the UTF-8 text
`"<kind>\n"` followed by one `"<part>:<encoding>:<sha256 of file bytes>\n"` line per
published file, sorted by part. Parts are the map roles of a set, `file` for an image
or archive (encoding `-` for an archive), and `posx` … `negz` for faces. Names and
directories never enter the id: moving or renaming keeps it; changing any published
byte, adding or removing a published map, or changing an encoding replaces it, because
consumers serve files under immutable `/assets/<id>/<file>` URLs. Adding a role to the
role table re-identifies every asset with a map of that role.

**Encodings** describe the bytes as they are; nothing is converted:

| File or part | Default | Why |
| --- | --- | --- |
| any `.exr` or `.hdr` file, whatever its part | `linear` | float images hold linear values |
| `albedo`, `emissive` | `srgb` | glTF baseColorTexture, emissiveTexture |
| `normal`, `roughness`, `metallic`, `ao`, `height`, `opacity`, `arm`, `specular` | `linear` | data maps |
| cube faces | `srgb` | |
| `file` (a single image) | `srgb` | |

A matching `[[encoding]]` rule wins over every default, the float one included. The
rule's `role` is the part: a single image is part `file`, even though a texture image
appears in the manifest as `maps.albedo`.

**Published** are sets with an albedo, images and cubes that have at least one tag,
a matching `[[source]]` rule, and a licence other than `unknown` or `private`.
Identical assets (same id) publish once: `path` from the first by location, the other
locations' manifest paths in `also`, tags unioned; differing `source`, `license` or
`attribution` among them (or a copy with no rule) publishes none (`conflict`).

## `catalog.json`: the catalog

`{"version": 1, "assets": [...], "uncatalogued": [paths]}`, every asset sorted by
`path` then `name`. Each entry: `id` (absent for a set without albedo), `kind`, `path`
(the set or cube directory, or the file), `name`, `members` (`{path, role?, encoding?}`;
`encoding` only on published parts), `tags`, `published`, `reason` when not published,
and `source`, `license`, `attribution`, `evidence` copied from the matching rule. It
is for people and the tool's checks; consumers read only `assets.json`.

`reason`, first that applies: `packed` (archive), `no-albedo`, `no-source`,
`unknown-license`, `private`, `untagged`, `conflict`.

## `sources.toml`: provenance, tags, encodings, kinds

```toml
[[source]]                       # longest matching prefix wins
prefix = "skyboxes/mountain-path"
source = "https://www.humus.name/index.php?page=Textures"
license = "CC-BY-3.0"
attribution = "Emil Persson (Humus)"
evidence = "readme.txt in the directory; checked 2026-11-09"

[[tags]]                         # every matching rule applies, shortest prefix first
prefix = "textures/3d/3dtextures-me/Paper and Cardboard"
add = ["paper"]                  # and/or remove = [...]

[[encoding]]                     # longest matching prefix for that role wins; a single image's role is "file"
prefix = "textures/3d/example"
role = "specular"
encoding = "srgb"
evidence = "colour specular maps, per the bundled readme"

[[kind]]                         # overrides the default by top directory
prefix = "textures/2d/skies"
kind = "environment"
```

A prefix is a relative POSIX path (no `..`, no empty segment, no leading or trailing
`/`) and matches a location equal to it or below it, by whole segments. The tool
rejects, naming the file, rule number and field: unknown tables or fields; a missing
required field or an empty string; two rules of one table with the same prefix (and
role, for encodings); a `license` that is not `unknown`, `private` or a token
`[A-Za-z0-9][A-Za-z0-9.+-]*`; a missing `evidence` unless the licence is `unknown`;
a `CC-BY…` licence without `attribution`; a tag not matching `[a-z][a-z0-9-]*`; a
`[[tags]]` rule with neither `add` nor `remove`; an encoding other than `srgb`/`linear`
or a role that is not a published part; a kind outside the four. Default kinds:
`textures` → texture, `env` → environment, `skyboxes` → skybox, `models` → model;
an asset under any other top directory needs a `[[kind]]` rule.

Tags are explicit only and name material families a composition could ask for;
consumers sample the union of tags, so scene words are not tags.

## Commands

```sh
bin/asset-catalog --root <tree> build    # write catalog.json, then assets.json; print the summary
bin/asset-catalog --root <tree> check    # recompute in memory; writes nothing
```

`ASSET_CATALOG_ROOT` stands in for `--root`; one of them is required (exit 2
otherwise). `--json` prints one JSON value; failures then go to stderr as
`{"error":{"kind","detail"}}`. Exit 0 on success, 1 on failure or check errors.

`build` prints `published N`, `unpublished <reason> N`, then one line per untagged
asset, uncatalogued file, duplicate group, conflict (both rule prefixes and the
fields that differ), replaced id and unused encoding rule. `--json` prints the same
as one object with the keys `published`, `unpublished`, `untagged`, `uncatalogued`,
`duplicates`, `conflicts`, `replaced` and `unused_encodings`.

- **Untagged** lines carry candidate tag words from the asset's path below its top
  directory, with a file's extension removed and numbers, resolutions (`2k`) and the
  words `and`, `sd`, `png` and `jpg` dropped.
- **Replaced** lines (`replaced <path> <old> -> <new|none>`) compare each path of the
  previous `assets.json` with the new manifest, so a consumer's goldens can be updated
  deliberately. A path now publishing another id is reported with the new id. A path
  no longer published is reported `-> none` only when its old id is published nowhere
  else; a rename or move that keeps the id is not reported.
- **Unused encoding** lines (`unused encoding <prefix> role <role>`) name each
  `[[encoding]]` rule whose prefix and role match no encoded part of any asset, so an
  inert rule is visible. A rule with role `albedo` over single images adds the hint
  that they take role `file`.

`check` prints nothing when clean. Errors: `missing`, `malformed` or `stale` for
either document; rebuild. Warnings: `uncatalogued`, `unknown_license`, `untagged`;
write a rule in `sources.toml` to clear one, or leave it.

Failure kinds: `root_missing`, `sources_missing` (write `sources.toml`),
`sources_invalid` (fix the named rule, or add a `[[kind]]` rule for the top-level
entry an asset sits under, a file at the root included), `previous_malformed` (remove `assets.json`
and build again), `read_failed` (an unreadable file or directory, named), `write_failed`.
