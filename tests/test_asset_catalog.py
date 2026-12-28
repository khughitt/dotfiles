"""asset-catalog against fixture trees built in temporary directories; never reads a real asset tree."""
import hashlib
import importlib.machinery
import importlib.util
import os
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).resolve().parents[1] / "bin/asset-catalog"
loader = importlib.machinery.SourceFileLoader("asset_catalog", str(TOOL))
spec = importlib.util.spec_from_loader("asset_catalog", loader)
assert spec is not None
ac = importlib.util.module_from_spec(spec)
loader.exec_module(ac)


class TreeCase(unittest.TestCase):
    def tree(self, spec: dict[str, bytes]) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for rel, data in spec.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return root


def files(directory: str, *names: str) -> dict[str, bytes]:
    return {f"{directory}/{name}": f"{directory}/{name}".encode() for name in names}


def roles(asset) -> dict[str, str]:
    return {m.role: m.path for m in asset.members if m.role is not None}


def supporting(asset) -> set[str]:
    return {m.path for m in asset.members if m.role is None}


def named(scan, name: str):
    found = [a for a in scan.assets if a.name == name]
    if len(found) != 1:
        raise AssertionError(f"{len(found)} assets named {name!r}: {[a.name for a in scan.assets]}")
    return found[0]


D = "textures/3d/m"


class ScanTests(TreeCase):
    def test_3dtextures_lower_style(self):
        d = f"{D}/Wood/W_001_SD"
        root = self.tree(files(d, "W_001_basecolor.jpg", "W_001_normal.jpg", "W_001_roughness.jpg",
                               "W_001_height.png", "W_001_ambientOcclusion.jpg", "Material_12.jpg"))
        scan = ac.scan(root)
        self.assertEqual(len(scan.assets), 1)
        asset = scan.assets[0]
        self.assertEqual((asset.shape, asset.top, asset.location, asset.name), ("set", "textures", d, "W_001"))
        self.assertEqual(set(roles(asset)), {"albedo", "normal", "roughness", "height", "ao"})
        self.assertEqual(supporting(asset), {f"{d}/Material_12.jpg"})
        self.assertEqual(scan.uncatalogued, ())

    def test_3dtextures_upper_style(self):
        d = f"{D}/Stone/S_002_SD"
        root = self.tree(files(d, "S_002_COLOR.jpg", "S_002_NORM.jpg", "S_002_ROUGH.jpg", "S_002_DISP.png",
                               "S_002_OCC.jpg", "S_002_Opacity.jpg"))
        asset = named(ac.scan(root), "S_002")
        self.assertEqual(set(roles(asset)), {"albedo", "normal", "roughness", "height", "ao", "opacity"})

    def test_ambientcg_style_prefers_gl(self):
        d = "textures/3d/Polyhaven/Paper001_1K-PNG"
        root = self.tree(files(d, "Paper001_1K-PNG_Color.png", "Paper001_1K-PNG_NormalGL.png",
                               "Paper001_1K-PNG_NormalDX.png", "Paper001_1K-PNG.mtlx", "Paper001_1K-PNG.usdc",
                               "Paper001.png"))
        scan = ac.scan(root)
        self.assertEqual(len(scan.assets), 1)
        asset = scan.assets[0]
        r = roles(asset)
        self.assertEqual(r["normal"], f"{d}/Paper001_1K-PNG_NormalGL.png")
        self.assertEqual(r["normal-dx"], f"{d}/Paper001_1K-PNG_NormalDX.png")
        self.assertEqual(set(r), {"albedo", "normal", "normal-dx"})
        self.assertEqual(supporting(asset), {f"{d}/Paper001_1K-PNG.mtlx", f"{d}/Paper001_1K-PNG.usdc",
                                             f"{d}/Paper001.png"})

    def test_dx_only_normal_never_normal(self):
        root = self.tree(files(f"{D}/x", "S_basecolor.png", "S_NormalDX.png"))
        asset = named(ac.scan(root), "S")
        self.assertEqual(set(roles(asset)), {"albedo", "normal-dx"})

    def test_multiword_suffixes(self):
        spec = {}
        spec |= files(f"{D}/Fabric/Fabric_023_SD", "Fabric_023_Base Color.jpg", "Fabric_023_Ambient Occlusion.jpg")
        spec |= files(f"{D}/Metal/Metal_Rusted_007_SD", "Metal_007_Ambient_Occlusion.jpg", "Metal_007_Base_Color.jpg")
        spec |= files(f"{D}/Concrete/Concrete_Wall_001_SD", "Concrete_Wall_001_ambient_occlusion.jpg",
                      "Concrete_Wall_001_basecolor.jpg")
        scan = ac.scan(self.tree(spec))
        self.assertEqual(len(scan.assets), 3)
        for name in ("Fabric_023", "Metal_007", "Concrete_Wall_001"):
            self.assertEqual(set(roles(named(scan, name))), {"albedo", "ao"}, name)

    def test_more_real_spellings(self):
        spec = {}
        spec |= files(f"{D}/a", "Gun_Metal_Scratched_001_COLOR.jpg", "Gun_Metal_Scratched_001_METAL.jpg")
        spec |= files(f"{D}/b", "Bark_Pine_001_COLOR.jpg", "Bark_Pine_001_NORMa.jpg")
        spec |= files(f"{D}/c", "Ground_Dirt_006_COLOR.jpg", "Ground_Dirt_006_DISPa.png")
        spec |= files(f"{D}/d", "Metal_002_basecolor.png", "Metal_002_normal .png")
        scan = ac.scan(self.tree(spec))
        self.assertEqual(roles(named(scan, "Gun_Metal_Scratched_001"))["metallic"],
                         f"{D}/a/Gun_Metal_Scratched_001_METAL.jpg")
        self.assertEqual(roles(named(scan, "Bark_Pine_001"))["normal"], f"{D}/b/Bark_Pine_001_NORMa.jpg")
        self.assertEqual(roles(named(scan, "Ground_Dirt_006"))["height"], f"{D}/c/Ground_Dirt_006_DISPa.png")
        self.assertEqual(roles(named(scan, "Metal_002"))["normal"], f"{D}/d/Metal_002_normal .png")
        self.assertEqual(len(scan.assets), 4)

    def test_orphan_bases_fold_into_albedo_base(self):
        spec = {}
        spec |= files(f"{D}/p", "Metal_Pattern_001_COLOR.jpg", "Metal_Pattern_001_DISP.png",
                      "Metal_Pattern_001_DISP_ROUGH.jpg", "Metal_Pattern_001_NORM.jpg")
        spec |= files(f"{D}/g", "Grass_003_COLOR.jpg", "Grass_003_NRM.jpg", "Grass_0034_ROUGH.jpg",
                      "Grass_004_OCC.jpg")
        scan = ac.scan(self.tree(spec))
        self.assertEqual(len(scan.assets), 2)
        pattern = roles(named(scan, "Metal_Pattern_001"))
        self.assertEqual(set(pattern), {"albedo", "height", "roughness", "normal"})
        self.assertEqual(pattern["roughness"], f"{D}/p/Metal_Pattern_001_DISP_ROUGH.jpg")
        grass = roles(named(scan, "Grass_003"))
        self.assertEqual(set(grass), {"albedo", "normal", "roughness", "ao"})
        self.assertEqual(grass["ao"], f"{D}/g/Grass_004_OCC.jpg")

    def test_orphan_role_already_filled_is_supporting(self):
        root = self.tree(files(f"{D}/o", "A_COLOR.jpg", "A_ROUGH.jpg", "B_ROUGH.jpg"))
        asset = named(ac.scan(root), "A")
        self.assertEqual(roles(asset)["roughness"], f"{D}/o/A_ROUGH.jpg")
        self.assertEqual(supporting(asset), {f"{D}/o/B_ROUGH.jpg"})

    def test_copy_token_loses_tie(self):
        d = f"{D}/Fabric/Fabric_012_SD"
        root = self.tree(files(d, "Fabric_012_NORM.jpg", "Fabric_012_OCC(1).jpg", "Fabric_012_OCC.jpg",
                               "Fabric_012_COLOR.jpg"))
        asset = named(ac.scan(root), "Fabric_012")
        self.assertEqual(roles(asset)["ao"], f"{d}/Fabric_012_OCC.jpg")
        self.assertEqual(supporting(asset), {f"{d}/Fabric_012_OCC(1).jpg"})

    def test_copy_suffix_stripped(self):
        d = f"{D}/Metal Pattern/Metal_Pattern_005_SD (1)"
        root = self.tree(files(d, "Metal_Pattern_005_basecolor (1).jpg", "Metal_Pattern_005_normal (1).jpg"))
        scan = ac.scan(root)
        self.assertEqual(len(scan.assets), 1)
        asset = scan.assets[0]
        self.assertEqual(asset.name, "Metal_Pattern_005")
        self.assertEqual(set(roles(asset)), {"albedo", "normal"})

    def test_polyhaven_textures_subdir(self):
        d = "textures/3d/Polyhaven/moon_1k"
        root = self.tree(files(d, "moon_1k.gltf", "moon.bin", "textures/moon_diff_1k.jpg",
                               "textures/moon_nor_gl_1k.jpg", "textures/moon_arm_1k.jpg"))
        scan = ac.scan(root)
        self.assertEqual(len(scan.assets), 1)
        asset = scan.assets[0]
        self.assertEqual((asset.location, asset.name), (d, "moon"))
        self.assertEqual(set(roles(asset)), {"albedo", "normal", "arm"})
        self.assertEqual(supporting(asset), {f"{d}/moon_1k.gltf", f"{d}/moon.bin"})

    def test_trailing_variants_share_unsuffixed_map(self):
        d = f"{D}/Metal/Metal_Corrugated_005_SD"
        root = self.tree(files(d, "Metal_Corrugated_005_basecolor_A.jpg", "Metal_Corrugated_005_basecolor_B.jpg",
                               "Metal_Corrugated_005_normal_A.jpg", "Metal_Corrugated_005_normal_B.jpg",
                               "Metal_Corrugated_005_height.png", "Material_568 copy.png"))
        scan = ac.scan(root)
        self.assertEqual(sorted(a.name for a in scan.assets), ["Metal_Corrugated_005_A", "Metal_Corrugated_005_B"])
        a, b = named(scan, "Metal_Corrugated_005_A"), named(scan, "Metal_Corrugated_005_B")
        for asset, letter in ((a, "A"), (b, "B")):
            r = roles(asset)
            self.assertEqual(set(r), {"albedo", "normal", "height"})
            self.assertEqual(r["albedo"], f"{d}/Metal_Corrugated_005_basecolor_{letter}.jpg")
            self.assertEqual(r["height"], f"{d}/Metal_Corrugated_005_height.png")
            self.assertEqual(asset.location, d)
        preview = f"{d}/Material_568 copy.png"
        self.assertEqual([preview in supporting(x) for x in (a, b)].count(True), 1)

    def test_variant_own_map_beats_shared(self):
        d = f"{D}/v"
        root = self.tree(files(d, "W_COLOR_A.jpg", "W_DISP.png", "W_DISP_A.png"))
        asset = named(ac.scan(root), "W_A")
        self.assertEqual(roles(asset)["height"], f"{d}/W_DISP_A.png")
        self.assertEqual(supporting(asset), {f"{d}/W_DISP.png"})

    def test_variants_before_role_split_by_base(self):
        root = self.tree(files(f"{D}/x", "X_A_basecolor.jpg", "X_A_normal.jpg", "X_B_basecolor.jpg"))
        scan = ac.scan(root)
        self.assertEqual(sorted(a.name for a in scan.assets), ["X_A", "X_B"])
        self.assertEqual(set(roles(named(scan, "X_A"))), {"albedo", "normal"})

    def test_duplicate_role_extension_order(self):
        d = f"{D}/s"
        root = self.tree(files(d, "S_basecolor.jpg", "S_basecolor.png"))
        asset = named(ac.scan(root), "S")
        self.assertEqual(roles(asset)["albedo"], f"{d}/S_basecolor.png")
        self.assertEqual(supporting(asset), {f"{d}/S_basecolor.jpg"})

    def test_cube_with_readme(self):
        faces = [f"{f}.jpg" for f in ("posx", "negx", "posy", "negy", "posz", "negz")]
        d = "skyboxes/mountain-path"
        scan = ac.scan(self.tree(files(d, *faces, "readme.txt")))
        self.assertEqual(len(scan.assets), 1)
        cube = scan.assets[0]
        self.assertEqual((cube.shape, cube.location, cube.name), ("cube", d, "mountain-path"))
        self.assertEqual(set(roles(cube)), {"posx", "negx", "posy", "negy", "posz", "negz"})
        self.assertEqual(supporting(cube), {f"{d}/readme.txt"})

        scan = ac.scan(self.tree(files(d, *faces, "readme.txt", "preview.jpg")))
        self.assertFalse(any(a.shape == "cube" for a in scan.assets))

    def test_archives_images_uncatalogued(self):
        root = self.tree({
            "models/a.gltf.zip": b"z", "env/sky.EXR": b"e", "textures/2d/x/1.jpg": b"i",
            "textures/3d/P/loose.blend": b"b", "textures/3d/m/Tiles/Tiles_025a_SD/Material_953.jpg": b"m",
            "models/stray.png": b"s",
        })
        scan = ac.scan(root)
        shapes = {a.location: (a.shape, a.name, roles(a)) for a in scan.assets}
        self.assertEqual(shapes, {
            "models/a.gltf.zip": ("archive", "a.gltf.zip", {"file": "models/a.gltf.zip"}),
            "env/sky.EXR": ("image", "sky.EXR", {"file": "env/sky.EXR"}),
            "textures/2d/x/1.jpg": ("image", "1.jpg", {"file": "textures/2d/x/1.jpg"}),
        })
        self.assertEqual(scan.uncatalogued, ("models/stray.png", "textures/3d/P/loose.blend",
                                             "textures/3d/m/Tiles/Tiles_025a_SD/Material_953.jpg"))

    def test_role_suffixes_in_image_tops_stay_images(self):
        d = "textures/2d/oga"
        spec = files(d, "rock_diffuse.png", "brick_normal.png", "grass_rough.png")
        spec |= files("env/hdri", "sky_diffuse.exr", "sky_specular.exr")
        spec |= files("textures/2d/x/textures", "wall_diff.png")
        scan = ac.scan(self.tree(spec))
        self.assertEqual({a.location: (a.shape, roles(a)) for a in scan.assets},
                         {p: ("image", {"file": p}) for p in spec})
        self.assertEqual(scan.uncatalogued, ())

    def test_cube_in_image_top_beside_role_named_image(self):
        faces = files("env/sky/cube", *(f"{f}.png" for f in ("posx", "negx", "posy", "negy", "posz", "negz")))
        scan = ac.scan(self.tree(faces | files("env/sky", "sky_diffuse.png")))
        self.assertEqual({a.location: a.shape for a in scan.assets},
                         {"env/sky/cube": "cube", "env/sky/sky_diffuse.png": "image"})

    def test_skips_reserved_dot_and_symlinks(self):
        root = self.tree({
            "assets.json": b"{}", "catalog.json": b"{}", "sources.toml": b"", "README.md": b"r",
            ".asset-catalog-assets.json.tmp": b"t", ".dropbox": b"d", "textures/README.md": b"n",
            "textures/2d/.hidden/x.jpg": b"h", "textures/2d/a.jpg": b"a",
        })
        os.symlink(root / "textures/2d/a.jpg", root / "textures/2d/link.jpg")
        os.symlink(root / "textures/2d", root / "textures/linked-dir")
        scan = ac.scan(root)
        seen = {m.path for a in scan.assets for m in a.members} | set(scan.uncatalogued)
        self.assertEqual(seen, {"textures/README.md", "textures/2d/a.jpg"})
        self.assertEqual(scan.uncatalogued, ("textures/README.md",))

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads unreadable directories")
    def test_unreadable_directory_raises_catalog_error(self):
        root = self.tree({"textures/a/S_basecolor.png": b"A", "textures/b/locked/T_basecolor.png": b"T"})
        locked = root / "textures/b/locked"
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o755)
        with self.assertRaises(ac.CatalogError) as caught:
            ac.scan(root)
        self.assertIn("textures/b/locked", str(caught.exception))

    def test_every_file_accounted(self):
        spec = {}
        spec |= files(f"{D}/Wood/W_001_SD", "W_001_basecolor.jpg", "W_001_normal.jpg", "Material_12.jpg")
        spec |= files(f"{D}/Metal/MC_SD", "MC_basecolor_A.jpg", "MC_basecolor_B.jpg", "MC_height.png", "pre.png")
        spec |= files(f"{D}/g", "Grass_003_COLOR.jpg", "Grass_0034_ROUGH.jpg", "notes.txt")
        spec |= files("textures/3d/Polyhaven/moon_1k", "moon_1k.gltf", "textures/moon_diff_1k.jpg")
        spec |= files("skyboxes/c", "posx.jpg", "negx.jpg", "posy.jpg", "negy.jpg", "posz.jpg", "negz.jpg", "r.txt")
        spec |= {"models/a.zip": b"z", "env/e.hdr": b"h", "models/x.blend": b"x", f"{D}/s/S_basecolor.jpg": b"1",
                 f"{D}/s/S_basecolor.png": b"2", f"{D}/s/sub/extra.txt": b"3"}
        root = self.tree(spec)
        scan = ac.scan(root)
        counts: dict[str, int] = {}
        for asset in scan.assets:
            for member in asset.members:
                counts[member.path] = counts.get(member.path, 0) + 1
        self.assertEqual(set(counts) | set(scan.uncatalogued), set(spec))
        self.assertFalse(set(counts) & set(scan.uncatalogued))
        self.assertEqual({p for p, n in counts.items() if n > 1}, {f"{D}/Metal/MC_SD/MC_height.png"})
        self.assertEqual(list(scan.assets), sorted(scan.assets, key=lambda a: (a.location, a.name)))


def asset_at(location: str, shape: str = "set") -> "ac.Asset":
    return ac.Asset(shape, location.split("/")[0], location, location.rsplit("/", 1)[-1], ())


SOURCE = 'source = "s"\nlicense = "CC0-1.0"\nevidence = "e"\n'


class RulesTests(TreeCase):
    def rules(self, text: str):
        root = self.tree({"sources.toml": text.encode()})
        return ac.load_rules(root / "sources.toml")

    def assertRejected(self, text: str, *needles: str):
        with self.assertRaises(ac.SourcesError) as caught:
            self.rules(text)
        for needle in needles:
            self.assertIn(needle, str(caught.exception))

    def test_empty_file_loads(self):
        rules = self.rules("")
        self.assertIsNone(rules.provenance("textures/a"))
        self.assertEqual(rules.tags("textures/a"), ())

    def test_longest_prefix_wins(self):
        rules = self.rules(
            '[[source]]\nprefix = "textures"\nsource = "outer"\nlicense = "CC0-1.0"\nevidence = "e1"\n'
            '[[source]]\nprefix = "textures/3d/a"\nsource = "inner"\nlicense = "CC-BY-4.0"\n'
            'attribution = "A. Person"\nevidence = "e2"\n')
        inner = rules.provenance("textures/3d/a/set")
        self.assertEqual(inner, ac.Provenance("inner", "CC-BY-4.0", "A. Person", "e2", "textures/3d/a"))
        self.assertEqual(rules.provenance("textures/3d/b").source, "outer")
        self.assertEqual(rules.provenance("textures/3d/a").rule, "textures/3d/a")
        self.assertIsNone(rules.provenance("env/x.exr"))

    def test_prefix_matches_whole_segments(self):
        rules = self.rules(f'[[source]]\nprefix = "textures/3d/Poly"\n{SOURCE}')
        self.assertIsNone(rules.provenance("textures/3d/Polyhaven/x"))
        self.assertIsNotNone(rules.provenance("textures/3d/Poly/x"))

    def test_prefix_with_spaces_matches(self):
        rules = self.rules('[[source]]\nprefix = "textures/3d/m/Paper and Cardboard"\n' + SOURCE
                           + '[[tags]]\nprefix = "textures/3d/m/Paper and Cardboard"\nadd = ["paper"]\n')
        location = "textures/3d/m/Paper and Cardboard/Paper_001_SD"
        self.assertEqual(rules.provenance(location).source, "s")
        self.assertEqual(rules.tags(location), ("paper",))

    def test_evidence_required_unless_unknown(self):
        self.assertRejected('[[source]]\nprefix = "a"\nsource = "s"\nlicense = "CC0-1.0"\n', "[[source]] 1", "evidence")
        rules = self.rules('[[source]]\nprefix = "a"\nsource = "s"\nlicense = "unknown"\n')
        self.assertEqual(rules.provenance("a/b").license, "unknown")

    def test_cc_by_requires_attribution(self):
        base = '[[source]]\nprefix = "a"\nsource = "s"\nevidence = "e"\n'
        self.assertRejected(base + 'license = "CC-BY-3.0"\n', "[[source]] 1", "attribution")
        self.assertRejected(base + 'license = "cc-by-sa-4.0"\nattribution = "  "\n', "[[source]] 1", "attribution")
        self.assertRejected(base + 'license = "CC-BY"\n', "attribution")
        self.assertIsNone(self.rules(base + 'license = "CC0-1.0"\n').provenance("a").attribution)
        self.assertEqual(self.rules(base + 'license = "CC-BYX-1.0"\n').provenance("a").license, "CC-BYX-1.0")

    def test_bad_license_token_rejected(self):
        self.assertRejected('[[source]]\nprefix = "a"\nsource = "s"\nlicense = "CC0 1.0"\nevidence = "e"\n',
                            "[[source]] 1", "license")

    def test_unknown_key_rejected(self):
        self.assertRejected(f'[[source]]\nprefix = "a"\n{SOURCE}licence = "x"\n', "[[source]] 1", "licence")
        self.assertRejected('[[sources]]\nprefix = "a"\n', "sources")

    def test_duplicate_prefix_rejected(self):
        self.assertRejected(f'[[source]]\nprefix = "a"\n{SOURCE}[[source]]\nprefix = "a"\n{SOURCE}',
                            "[[source]] 2", "prefix")
        self.assertRejected('[[encoding]]\nprefix = "a"\nrole = "ao"\nencoding = "srgb"\nevidence = "e"\n' * 2,
                            "[[encoding]] 2")
        self.rules('[[encoding]]\nprefix = "a"\nrole = "ao"\nencoding = "srgb"\nevidence = "e"\n'
                   '[[encoding]]\nprefix = "a"\nrole = "arm"\nencoding = "srgb"\nevidence = "e"\n')

    def test_bad_prefix_rejected(self):
        for prefix in ("/a", "a/", "a/../b", "", "a//b"):
            self.assertRejected(f'[[source]]\nprefix = "{prefix}"\n{SOURCE}', "[[source]] 1", "prefix")

    def test_tags_shortest_first_add_then_remove(self):
        rules = self.rules('[[tags]]\nprefix = "textures/3d/a/b"\nremove = ["stone"]\nadd = ["slate"]\n'
                           '[[tags]]\nprefix = "textures/3d/a"\nadd = ["stone"]\n')
        self.assertEqual(rules.tags("textures/3d/a/b/x"), ("slate",))
        self.assertEqual(rules.tags("textures/3d/a/c"), ("stone",))

    def test_tags_rule_needs_add_or_remove(self):
        self.assertRejected('[[tags]]\nprefix = "a"\n', "[[tags]] 1")

    def test_bad_tag_rejected(self):
        self.assertRejected('[[tags]]\nprefix = "a"\nadd = ["Stone"]\n', "[[tags]] 1", "Stone")

    def test_encoding_defaults(self):
        rules = self.rules("")
        self.assertEqual(rules.encoding("textures/a", "albedo", "a_color.png"), "srgb")
        self.assertEqual(rules.encoding("textures/a", "emissive", "a_emissive.png"), "srgb")
        self.assertEqual(rules.encoding("textures/a", "specular", "a_spec.png"), "linear")
        self.assertEqual(rules.encoding("textures/a", "normal", "a_normal.png"), "linear")
        self.assertEqual(rules.encoding("env/a.exr", "file", "a.exr"), "linear")
        self.assertEqual(rules.encoding("env/a.HDR", "file", "a.HDR"), "linear")
        self.assertEqual(rules.encoding("textures/2d/a.jpg", "file", "a.jpg"), "srgb")
        self.assertEqual(rules.encoding("skyboxes/c", "posx", "posx.jpg"), "srgb")
        for part, name in (("albedo", "a_color.exr"), ("emissive", "a_emissive.HDR"), ("posx", "posx.hdr"),
                           ("negz", "negz.exr")):
            self.assertEqual(rules.encoding("textures/a", part, name), "linear", (part, name))

    def test_encoding_override_beats_float_default(self):
        rules = self.rules('[[encoding]]\nprefix = "skyboxes/c"\nrole = "posx"\nencoding = "srgb"\n'
                           'evidence = "tone-mapped faces"\n')
        self.assertEqual(rules.encoding("skyboxes/c", "posx", "posx.exr"), "srgb")
        self.assertEqual(rules.encoding("skyboxes/c", "negx", "negx.exr"), "linear")

    def test_encoding_override(self):
        rules = self.rules('[[encoding]]\nprefix = "textures/a"\nrole = "specular"\nencoding = "srgb"\n'
                           'evidence = "readme says sRGB"\n')
        self.assertEqual(rules.encoding("textures/a/s", "specular", "s_spec.png"), "srgb")
        self.assertEqual(rules.encoding("textures/a/s", "roughness", "s_rough.png"), "linear")
        self.assertEqual(rules.encoding("textures/b/s", "specular", "s_spec.png"), "linear")

    def test_encoding_unknown_role_rejected(self):
        for role in ("albdeo", "normal-dx"):
            self.assertRejected(f'[[encoding]]\nprefix = "a"\nrole = "{role}"\nencoding = "srgb"\nevidence = "e"\n',
                                "[[encoding]] 1", role)

    def test_kind_default_and_override(self):
        rules = self.rules('[[kind]]\nprefix = "textures/2d/sky"\nkind = "environment"\n')
        self.assertEqual(rules.kind(asset_at("textures/3d/a")), "texture")
        self.assertEqual(rules.kind(asset_at("env/a.exr", "image")), "environment")
        self.assertEqual(rules.kind(asset_at("skyboxes/c", "cube")), "skybox")
        self.assertEqual(rules.kind(asset_at("models/a.zip", "archive")), "model")
        self.assertEqual(rules.kind(asset_at("textures/2d/sky/a.jpg", "image")), "environment")
        self.assertRejected('[[kind]]\nprefix = "a"\nkind = "scene"\n', "[[kind]] 1", "kind")

    def test_unknown_top_segment_raises(self):
        with self.assertRaises(ac.SourcesError) as caught:
            self.rules("").kind(asset_at("audio/a"))
        self.assertIn("audio", str(caught.exception))

    def test_malformed_toml_rejected(self):
        self.assertRejected("[[source]\n", "sources.toml")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


CC0 = '[[source]]\nprefix = "{p}"\nsource = "https://example.org"\nlicense = "CC0-1.0"\nevidence = "page"\n'
TAG = '[[tags]]\nprefix = "{p}"\nadd = ["{t}"]\n'


def cc0(prefix: str) -> str:
    return CC0.format(p=prefix)


def tag(prefix: str, name: str = "wood") -> str:
    return TAG.format(p=prefix, t=name)


class AssembleTests(TreeCase):
    def build(self, spec: dict[str, bytes], sources: str, previous=None):
        root = self.tree(spec | {"sources.toml": sources.encode()})
        return ac.assemble(root, ac.scan(root), ac.load_rules(root / "sources.toml"), previous)

    def entry(self, result, path: str) -> dict:
        found = [e for e in result.catalog["assets"] if e["path"] == path]
        self.assertEqual(len(found), 1, path)
        return found[0]

    def ids(self, result) -> list[str]:
        return [e["id"] for e in result.manifest["assets"]]

    def published_set(self, files_: dict[str, bytes], sources: str = "") -> str:
        result = self.build(files_, sources or cc0("textures") + tag("textures"))
        (only,) = result.manifest["assets"]
        return only["id"]

    def test_id_formula(self):
        expected = hashlib.sha256(
            f"texture\nalbedo:srgb:{sha(b'A')}\nnormal:linear:{sha(b'N')}\n".encode()).hexdigest()[:16]
        self.assertEqual(ac.asset_id("texture", [("normal", "linear", sha(b"N")), ("albedo", "srgb", sha(b"A"))]),
                         expected)
        self.assertEqual(self.published_set({"textures/a/S_basecolor.png": b"A", "textures/a/S_normal.png": b"N"}),
                         expected)

    def test_id_stable_across_move_and_rename(self):
        one = self.published_set({"textures/a/S_basecolor.png": b"A", "textures/a/S_normal.png": b"N"})
        two = self.published_set({"textures/b/c/T_COLOR.png": b"A", "textures/b/c/T_NRM.png": b"N",
                                  "textures/b/c/preview.png": b"P"})
        self.assertEqual(one, two)

    def test_id_changes_on_secondary_map_byte_change(self):
        one = self.published_set({"textures/a/S_basecolor.png": b"A", "textures/a/S_normal.png": b"N"})
        two = self.published_set({"textures/a/S_basecolor.png": b"A", "textures/a/S_normal.png": b"N2"})
        self.assertNotEqual(one, two)

    def test_id_changes_on_added_map(self):
        one = self.published_set({"textures/a/S_basecolor.png": b"A"})
        two = self.published_set({"textures/a/S_basecolor.png": b"A", "textures/a/S_ao.png": b"O"})
        self.assertNotEqual(one, two)

    def test_id_changes_on_encoding_override(self):
        spec = {"textures/a/S_basecolor.png": b"A", "textures/a/S_spec.png": b"S"}
        one = self.published_set(spec)
        override = '[[encoding]]\nprefix = "textures/a"\nrole = "specular"\nencoding = "srgb"\nevidence = "e"\n'
        two = self.published_set(spec, cc0("textures") + tag("textures") + override)
        self.assertNotEqual(one, two)

    def test_shared_albedo_different_opacity_are_two_assets(self):
        result = self.build({
            "textures/w/Wood_Pattern_Coffers_002_SD/Wood_Pattern_Coffers_002_basecolor.jpg": b"same",
            "textures/w/Wood_Pattern_Coffers_003_SD/Wood_Pattern_Coffers_003_basecolor.jpg": b"same",
            "textures/w/Wood_Pattern_Coffers_003_SD/Wood_Pattern_Coffers_003_opacity.jpg": b"holes",
        }, cc0("textures") + tag("textures"))
        self.assertEqual(len(set(self.ids(result))), 2)
        self.assertEqual(result.duplicates, [])

    def test_identical_sets_merge_with_also_and_tag_union(self):
        result = self.build({
            "textures/x/A_SD/A_basecolor.png": b"A", "textures/x/A_SD/A_normal.png": b"N",
            "textures/y/B_SD/B_basecolor.png": b"A", "textures/y/B_SD/B_normal.png": b"N",
        }, cc0("textures") + tag("textures/x", "wood") + tag("textures/y", "bark"))
        (only,) = result.manifest["assets"]
        self.assertEqual(only["path"], "textures/x/A_SD/A_basecolor.png")
        self.assertEqual(only["also"], ["textures/y/B_SD/B_basecolor.png"])
        self.assertEqual(only["tags"], ["bark", "wood"])
        self.assertEqual(result.duplicates, [["textures/x/A_SD/A_basecolor.png", "textures/y/B_SD/B_basecolor.png"]])
        for location in ("textures/x/A_SD", "textures/y/B_SD"):
            entry = self.entry(result, location)
            self.assertTrue(entry["published"])
            self.assertEqual(entry["id"], only["id"])

    def test_identical_sets_differing_license_conflict(self):
        x = cc0("textures/x").replace('evidence = "page"', 'evidence = "page"\nattribution = "A"')
        y = ('[[source]]\nprefix = "textures/y"\nsource = "https://example.org"\nlicense = "CC-BY-4.0"\n'
             'attribution = "A"\nevidence = "page"\n')
        result = self.build({"textures/x/A_SD/A_basecolor.png": b"A", "textures/y/B_SD/B_basecolor.png": b"A"},
                            x + y + tag("textures"))
        self.assertEqual(result.manifest["assets"], [])
        self.assertEqual(result.conflicts, [{"paths": ["textures/x/A_SD", "textures/y/B_SD"],
                                             "rules": ["textures/x", "textures/y"], "fields": ["license"]}])
        for location in ("textures/x/A_SD", "textures/y/B_SD"):
            self.assertEqual(self.entry(result, location)["reason"], "conflict")

    def test_dx_normal_not_in_maps_or_id(self):
        spec = {"textures/a/S_basecolor.png": b"A", "textures/a/S_NormalDX.png": b"DX1"}
        result = self.build(spec, cc0("textures") + tag("textures"))
        (only,) = result.manifest["assets"]
        self.assertEqual(only["maps"], {"albedo": "textures/a/S_basecolor.png"})
        self.assertEqual(only["encodings"], {"albedo": "srgb"})
        changed = self.published_set(spec | {"textures/a/S_NormalDX.png": b"DX2"})
        self.assertEqual(only["id"], changed)

    def test_shared_variant_map_in_both_ids(self):
        spec = {"textures/m/MC_basecolor_A.jpg": b"a", "textures/m/MC_basecolor_B.jpg": b"b",
                "textures/m/MC_height.png": b"h1"}
        one = self.ids(self.build(spec, cc0("textures") + tag("textures")))
        two = self.ids(self.build(spec | {"textures/m/MC_height.png": b"h2"}, cc0("textures") + tag("textures")))
        self.assertEqual(len(one), 2)
        self.assertFalse(set(one) & set(two))

    def test_each_reason(self):
        sources = (cc0("models") + tag("models")
                   + tag("textures/noalb")
                   + cc0("textures/untagged")
                   + '[[source]]\nprefix = "textures/unknown"\nsource = "?"\nlicense = "unknown"\n'
                   + '[[source]]\nprefix = "textures/private"\nsource = "self"\nlicense = "private"\nevidence = "mine"\n'
                   + tag("textures/private") + cc0("textures/ok") + tag("textures/ok"))
        result = self.build({
            "models/a.zip": b"z",
            "textures/noalb/S_normal.png": b"n",
            "textures/nosrc/S_basecolor.png": b"1",
            "textures/unknown/S_basecolor.png": b"2",
            "textures/private/S_basecolor.png": b"3",
            "textures/untagged/S_basecolor.png": b"4",
            "textures/ok/S_basecolor.png": b"5",
        }, sources)
        reasons = {e["path"]: e.get("reason") for e in result.catalog["assets"]}
        self.assertEqual(reasons, {
            "models/a.zip": "packed", "textures/noalb": "no-albedo", "textures/nosrc": "no-source",
            "textures/unknown": "unknown-license", "textures/private": "private",
            "textures/untagged": "untagged", "textures/ok": None,
        })
        self.assertNotIn("id", self.entry(result, "textures/noalb"))
        self.assertIn("id", self.entry(result, "models/a.zip"))
        self.assertEqual([e["path"] for e in result.manifest["assets"]], ["textures/ok/S_basecolor.png"])
        self.assertEqual({e["path"]: e["published"] for e in result.catalog["assets"]}["textures/ok"], True)

    def test_manifest_shapes(self):
        faces = {f"skyboxes/c/{f}.jpg": f.encode() for f in ("posx", "negx", "posy", "negy", "posz", "negz")}
        sources = cc0("textures") + cc0("env") + cc0("skyboxes") + tag("textures") + tag("env", "sky") \
            + tag("skyboxes", "sky")
        result = self.build(faces | {
            "textures/3d/S_SD/S_basecolor.jpg": b"A", "textures/3d/S_SD/S_roughness.jpg": b"R",
            "textures/2d/x/1.jpg": b"I", "env/e.exr": b"E", "skyboxes/c/readme.txt": b"r"}, sources)
        by_path = {e["path"]: e for e in result.manifest["assets"]}
        common = {"source": "https://example.org", "license": "CC0-1.0"}
        set_id = ac.asset_id("texture", [("albedo", "srgb", sha(b"A")), ("roughness", "linear", sha(b"R"))])
        self.assertEqual(by_path["textures/3d/S_SD/S_basecolor.jpg"], common | {
            "id": set_id, "kind": "texture", "path": "textures/3d/S_SD/S_basecolor.jpg", "tags": ["wood"],
            "maps": {"albedo": "textures/3d/S_SD/S_basecolor.jpg", "roughness": "textures/3d/S_SD/S_roughness.jpg"},
            "encodings": {"albedo": "srgb", "roughness": "linear"}})
        self.assertEqual(by_path["textures/2d/x/1.jpg"], common | {
            "id": ac.asset_id("texture", [("file", "srgb", sha(b"I"))]), "kind": "texture",
            "path": "textures/2d/x/1.jpg", "tags": ["wood"], "maps": {"albedo": "textures/2d/x/1.jpg"},
            "encodings": {"albedo": "srgb"}})
        self.assertEqual(by_path["env/e.exr"], common | {
            "id": ac.asset_id("environment", [("file", "linear", sha(b"E"))]), "kind": "environment",
            "path": "env/e.exr", "tags": ["sky"], "encodings": {"file": "linear"}})
        cube = by_path["skyboxes/c"]
        self.assertEqual(cube["faces"], {f: f"skyboxes/c/{f}.jpg" for f in ("posx", "negx", "posy", "negy", "posz", "negz")})
        self.assertEqual(cube["encodings"], {f: "srgb" for f in cube["faces"]})
        self.assertEqual((cube["kind"], cube["tags"]), ("skybox", ["sky"]))
        self.assertEqual(cube["id"], ac.asset_id("skybox", [(f, "srgb", sha(f.encode())) for f in cube["faces"]]))
        self.assertEqual(result.manifest["version"], 1)
        self.assertEqual(self.ids(result), sorted(self.ids(result)))

    def test_catalog_lists_members_and_uncatalogued(self):
        attributed = '[[source]]\nprefix = "textures"\nsource = "s"\nlicense = "CC-BY-4.0"\nattribution = "Who"\nevidence = "page"\n'
        result = self.build({"textures/a/S_basecolor.png": b"A", "textures/a/S_NormalDX.png": b"D",
                             "textures/a/notes.txt": b"n", "models/x.blend": b"b"}, attributed + tag("textures"))
        entry = self.entry(result, "textures/a")
        self.assertEqual(entry["members"], [
            {"path": "textures/a/S_NormalDX.png", "role": "normal-dx"},
            {"path": "textures/a/S_basecolor.png", "role": "albedo", "encoding": "srgb"},
            {"path": "textures/a/notes.txt"},
        ])
        self.assertEqual({k: entry[k] for k in ("kind", "name", "tags", "published", "source", "license",
                                                "attribution", "evidence")},
                         {"kind": "texture", "name": "S", "tags": ["wood"], "published": True, "source": "s",
                          "license": "CC-BY-4.0", "attribution": "Who", "evidence": "page"})
        self.assertNotIn("reason", entry)
        self.assertEqual(result.catalog["uncatalogued"], ["models/x.blend"])
        self.assertEqual(result.catalog["version"], 1)
        (only,) = result.manifest["assets"]
        self.assertEqual(only["attribution"], "Who")

    def test_non_ascii_and_space_paths_roundtrip(self):
        location = "textures/3d/Pâte et Carton/Ünï 01_SD"
        result = self.build({f"{location}/Ünï 01_basecolor.png": b"A"},
                            cc0("textures/3d/Pâte et Carton") + tag("textures/3d/Pâte et Carton", "paper"))
        (only,) = result.manifest["assets"]
        self.assertEqual(only["path"], f"{location}/Ünï 01_basecolor.png")
        self.assertEqual(self.entry(result, location)["name"], "Ünï 01")

    def test_replaced_ids_reported(self):
        sources = cc0("textures") + tag("textures")
        first = self.build({"textures/y/S_basecolor.png": b"A", "textures/z/T_basecolor.png": b"T"}, sources)
        old = {e["path"]: e["id"] for e in first.manifest["assets"]}
        second = self.build({"textures/y/S_basecolor.png": b"A2", "textures/z/T_basecolor.png": b"T"},
                            sources, previous=first.manifest)
        new_y = {e["path"]: e["id"] for e in second.manifest["assets"]}["textures/y/S_basecolor.png"]
        self.assertEqual(second.replaced, [{"path": "textures/y/S_basecolor.png",
                                            "old": old["textures/y/S_basecolor.png"], "new": new_y}])
        gone = self.build({"textures/y/S_basecolor.png": b"A", "textures/z/T_basecolor.png": b"T"},
                          cc0("textures") + tag("textures/y"), previous=first.manifest)
        self.assertEqual(gone.replaced, [{"path": "textures/z/T_basecolor.png",
                                          "old": old["textures/z/T_basecolor.png"], "new": None}])
        moved = self.build({"textures/a/R_basecolor.png": b"A", "textures/y/S_basecolor.png": b"A",
                            "textures/z/T_basecolor.png": b"T"}, sources, previous=first.manifest)
        self.assertEqual({e["path"]: e.get("also") for e in moved.manifest["assets"]}["textures/a/R_basecolor.png"],
                         ["textures/y/S_basecolor.png"])
        self.assertEqual(moved.replaced, [])

    def test_replaced_suppresses_rename_but_not_disappearance_or_swap(self):
        sources = cc0("textures") + tag("textures")
        first = self.build({"textures/y/S_basecolor.png": b"A", "textures/z/T_basecolor.png": b"T"}, sources)
        old = {e["path"]: e["id"] for e in first.manifest["assets"]}
        renamed = self.build({"textures/y/S2_basecolor.png": b"A", "textures/z/T_basecolor.png": b"T"},
                             sources, previous=first.manifest)
        self.assertEqual(self.ids(renamed), self.ids(first))
        self.assertEqual(renamed.replaced, [])
        gone = self.build({"textures/y/S2_basecolor.png": b"A"}, sources, previous=first.manifest)
        self.assertEqual(gone.replaced, [{"path": "textures/z/T_basecolor.png",
                                          "old": old["textures/z/T_basecolor.png"], "new": None}])
        swapped = self.build({"textures/y/S_basecolor.png": b"T", "textures/z/T_basecolor.png": b"T"},
                             sources, previous=first.manifest)
        self.assertEqual(swapped.replaced, [{"path": "textures/y/S_basecolor.png",
                                             "old": old["textures/y/S_basecolor.png"],
                                             "new": old["textures/z/T_basecolor.png"]}])

    def test_untagged_lists_only_untagged_reason(self):
        result = self.build({
            "models/pack.zip": b"z",
            "textures/3d/m/Alpha Brushes/Brush_001_SD/Brush_001_basecolor.png": b"A",
            "textures/3d/m/Bark/Bark_001_SD/Bark_001_ROUGH.jpg": b"R",
            "textures/3d/p/moon_1k/textures/moon_diff_1k.jpg": b"M",
        }, cc0("textures") + cc0("models"))
        self.assertEqual(result.untagged, [
            {"path": "textures/3d/m/Alpha Brushes/Brush_001_SD",
             "candidates": ["3d", "m", "alpha", "brushes", "brush"]},
            {"path": "textures/3d/p/moon_1k", "candidates": ["3d", "p", "moon"]},
        ])

    def test_untagged_candidates_drop_file_extension(self):
        result = self.build({"textures/2d/open-game-art/461223101.jpg": b"I",
                             "textures/2d/open-game-art/mossy stone.png": b"M"}, cc0("textures"))
        self.assertEqual(result.untagged, [
            {"path": "textures/2d/open-game-art/461223101.jpg", "candidates": ["2d", "open", "game", "art"]},
            {"path": "textures/2d/open-game-art/mossy stone.png",
             "candidates": ["2d", "open", "game", "art", "mossy", "stone"]},
        ])

    def test_float_maps_publish_linear(self):
        result = self.build({"textures/3d/S_SD/S_basecolor.exr": b"A", "textures/3d/S_SD/S_emissive.hdr": b"E"},
                            cc0("textures") + tag("textures"))
        (only,) = result.manifest["assets"]
        self.assertEqual(only["encodings"], {"albedo": "linear", "emissive": "linear"})
        self.assertEqual(only["id"], ac.asset_id("texture", [("albedo", "linear", sha(b"A")),
                                                             ("emissive", "linear", sha(b"E"))]))

    def test_unused_encoding_rules_reported(self):
        rule = '[[encoding]]\nprefix = "{p}"\nrole = "{r}"\nencoding = "linear"\nevidence = "e"\n'
        sources = cc0("textures") + tag("textures") + "".join(rule.format(p=p, r=r) for p, r in (
            ("textures/2d/x", "albedo"),        # single images take part `file`
            ("textures/2d/x", "file"),          # used
            ("textures/3d/S_SD", "specular"),   # no specular map
            ("textures/3d", "albedo"),          # used, though textures/3d/S_SD/... is deeper
            ("textures/none", "normal"),        # no asset under it
        ))
        result = self.build({"textures/2d/x/1.jpg": b"I", "textures/3d/S_SD/S_basecolor.png": b"A"}, sources)
        self.assertEqual(result.unused_encodings, [
            {"prefix": "textures/2d/x", "role": "albedo", "hint": "single images take role 'file'"},
            {"prefix": "textures/3d/S_SD", "role": "specular"},
            {"prefix": "textures/none", "role": "normal"},
        ])
        image = {e["path"]: e for e in result.manifest["assets"]}["textures/2d/x/1.jpg"]
        self.assertEqual(image["encodings"], {"albedo": "linear"})

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads unreadable files")
    def test_unreadable_file_raises_catalog_error(self):
        root = self.tree({"textures/a/S_basecolor.png": b"A",
                          "sources.toml": (cc0("textures") + tag("textures")).encode()})
        target = root / "textures/a/S_basecolor.png"
        target.chmod(0)
        self.addCleanup(target.chmod, 0o644)
        with self.assertRaises(ac.CatalogError) as caught:
            ac.assemble(root, ac.scan(root), ac.load_rules(root / "sources.toml"), None)
        self.assertIn("textures/a/S_basecolor.png", str(caught.exception))


GOOD_TREE = {
    "textures/x/A_SD/A_basecolor.png": b"A", "textures/x/A_SD/A_normal.png": b"N",
    "textures/x/B_SD/B_basecolor.png": b"B",
}


class CliTests(TreeCase):
    def run_tool(self, *args: str, root: Path | None = None, env_root: Path | None = None):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": home.name}
        if env_root is not None:
            env["ASSET_CATALOG_ROOT"] = str(env_root)
        argv = [sys.executable, str(TOOL)] + (["--root", str(root)] if root is not None else []) + list(args)
        return subprocess.run(argv, env=env, capture_output=True, text=True, timeout=60)

    def good_root(self, sources: str | None = None) -> Path:
        text = sources if sources is not None else cc0("textures") + tag("textures")
        return self.tree(GOOD_TREE | {"sources.toml": text.encode()})

    def test_fresh_build_check_build_is_clean_and_byte_stable(self):
        root = self.good_root()
        first = self.run_tool("build", root=root)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("published 2", first.stdout.splitlines())
        documents = {name: (root / name).read_bytes() for name in ("catalog.json", "assets.json")}
        check = self.run_tool("check", root=root)
        self.assertEqual((check.returncode, check.stdout, check.stderr), (0, "", ""))
        again = self.run_tool("build", root=root)
        self.assertEqual(again.returncode, 0, again.stderr)
        for name, data in documents.items():
            self.assertEqual((root / name).read_bytes(), data, name)
        catalog = json.loads(documents["catalog.json"])
        listed = {m["path"] for a in catalog["assets"] for m in a["members"]} | set(catalog["uncatalogued"])
        self.assertFalse(listed & {"catalog.json", "assets.json", "sources.toml"})
        self.assertEqual(sorted(p.name for p in root.iterdir()),
                         ["assets.json", "catalog.json", "sources.toml", "textures"])
        manifest = json.loads(documents["assets.json"])
        self.assertEqual(documents["assets.json"].decode(),
                         json.dumps(manifest, sort_keys=True, indent=2, ensure_ascii=False) + "\n")

    def test_check_reports_stale_after_change(self):
        root = self.good_root()
        self.assertEqual(self.run_tool("build", root=root).returncode, 0)
        (root / "textures/x/A_SD/A_normal.png").write_bytes(b"N2")
        check = self.run_tool("check", root=root)
        self.assertEqual(check.returncode, 1)
        self.assertIn("error stale assets.json", check.stdout.splitlines())
        self.assertIn("error stale catalog.json", check.stdout.splitlines())

    def test_check_reports_missing_manifest(self):
        root = self.good_root()
        self.assertEqual(self.run_tool("build", root=root).returncode, 0)
        (root / "assets.json").unlink()
        (root / "catalog.json").write_text("{not json")
        check = self.run_tool("--json", "check", root=root)
        self.assertEqual(check.returncode, 1)
        findings = json.loads(check.stdout)["findings"]
        self.assertIn({"level": "error", "kind": "missing", "detail": "assets.json"}, findings)
        self.assertIn({"level": "error", "kind": "malformed", "detail": "catalog.json"}, findings)

    def test_check_warnings_exit_zero(self):
        sources = (cc0("textures/x/A_SD") + tag("textures/x/A_SD")
                   + '[[source]]\nprefix = "textures/x/B_SD"\nsource = "?"\nlicense = "unknown"\n')
        root = self.tree(GOOD_TREE | {"sources.toml": sources.encode(), "models/x.blend": b"b",
                                      "textures/x/C_SD/C_basecolor.png": b"C"}
                         | {"sources.toml": (sources + cc0("textures/x/C_SD")).encode()})
        self.assertEqual(self.run_tool("build", root=root).returncode, 0)
        check = self.run_tool("check", root=root)
        self.assertEqual(check.returncode, 0, check.stdout)
        lines = check.stdout.splitlines()
        self.assertIn("warning uncatalogued models/x.blend", lines)
        self.assertIn("warning unknown_license textures/x/B_SD", lines)
        self.assertIn("warning untagged textures/x/C_SD: x, c", lines)
        self.assertFalse(any(line.startswith("error") for line in lines))

    def test_build_without_sources_fails(self):
        root = self.tree(GOOD_TREE)
        result = self.run_tool("--json", "build", root=root)
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertEqual(json.loads(result.stderr)["error"]["kind"], "sources_missing")
        self.assertFalse((root / "assets.json").exists())

    def test_malformed_previous_manifest_fails(self):
        for bad in ("{oops", '{"version": 1, "assets": [{"path": "x"}]}', "[]"):
            root = self.good_root()
            (root / "assets.json").write_text(bad)
            result = self.run_tool("--json", "build", root=root)
            self.assertEqual(result.returncode, 1, bad)
            error = json.loads(result.stderr)["error"]
            self.assertEqual(error["kind"], "previous_malformed")
            self.assertIn("remove", error["detail"])
            self.assertEqual((root / "assets.json").read_text(), bad)
            self.assertFalse((root / "catalog.json").exists())

    def test_bad_sources_reports_rule(self):
        root = self.good_root('[[source]]\nprefix = "textures"\nsource = "s"\nlicense = "CC0-1.0"\n')
        result = self.run_tool("build", root=root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("[[source]] 1", result.stderr)
        self.assertIn("evidence", result.stderr)

    def test_cc_by_without_attribution_fails_build(self):
        root = self.good_root('[[source]]\nprefix = "textures"\nsource = "s"\nlicense = "CC-BY-4.0"\n'
                              'evidence = "e"\n' + tag("textures"))
        result = self.run_tool("--json", "build", root=root)
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        error = json.loads(result.stderr)["error"]
        self.assertEqual(error["kind"], "sources_invalid")
        self.assertIn("attribution", error["detail"])
        self.assertEqual(sorted(p.name for p in root.iterdir()), ["sources.toml", "textures"])

    def test_conflict_report_names_both_rules(self):
        sources = (cc0("textures/x") + tag("textures")
                   + '[[source]]\nprefix = "textures/y"\nsource = "https://example.org"\nlicense = "CC-BY-4.0"\n'
                   'attribution = "A"\nevidence = "page"\n')
        root = self.tree({"textures/x/A_basecolor.png": b"A", "textures/y/B_basecolor.png": b"A",
                          "sources.toml": sources.encode()})
        human = self.run_tool("build", root=root)
        self.assertEqual(human.returncode, 0, human.stderr)
        self.assertIn("conflict textures/x = textures/y: rules textures/x | textures/y; differs license, attribution",
                      human.stdout.splitlines())
        data = json.loads(self.run_tool("--json", "build", root=root).stdout)
        self.assertEqual(data["conflicts"], [{"paths": ["textures/x", "textures/y"],
                                              "rules": ["textures/x", "textures/y"],
                                              "fields": ["license", "attribution"]}])
        self.assertEqual((data["published"], data["unpublished"]), (0, {"conflict": 2}))

    def test_build_json_summary(self):
        root = self.good_root(cc0("textures") + tag("textures/x/A_SD"))
        data = json.loads(self.run_tool("--json", "build", root=root).stdout)
        self.assertEqual(data, {"published": 1, "unpublished": {"untagged": 1},
                                "untagged": [{"path": "textures/x/B_SD", "candidates": ["x", "b"]}],
                                "uncatalogued": [], "duplicates": [], "conflicts": [], "replaced": [],
                                "unused_encodings": []})

    def test_no_root_is_usage_error(self):
        result = self.run_tool("build")
        self.assertEqual(result.returncode, 2)
        self.assertIn("usage:", result.stderr)
        self.assertIn("ASSET_CATALOG_ROOT", result.stderr)
        self.assertEqual(result.stdout, "")

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads unreadable directories")
    def test_unreadable_directory_fails_build(self):
        root = self.good_root()
        locked = root / "textures/x/B_SD"
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o755)
        result = self.run_tool("--json", "build", root=root)
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        error = json.loads(result.stderr)["error"]
        self.assertEqual(error["kind"], "read_failed")
        self.assertIn("textures/x/B_SD", error["detail"])
        self.assertFalse((root / "assets.json").exists())

    def test_non_ascii_space_path_through_build_and_check(self):
        location = "textures/3d/Pâte et Carton/Ünï 01_SD"
        albedo = f"{location}/Ünï 01_basecolor.png"
        root = self.tree({albedo: b"A", "sources.toml": (cc0("textures/3d/Pâte et Carton")
                                                         + tag("textures/3d/Pâte et Carton", "paper")).encode()})
        build = self.run_tool("build", root=root)
        self.assertEqual(build.returncode, 0, build.stderr)
        check = self.run_tool("check", root=root)
        self.assertEqual((check.returncode, check.stdout, check.stderr), (0, "", ""))
        raw = {name: (root / name).read_bytes() for name in ("catalog.json", "assets.json")}
        for name, data in raw.items():
            self.assertIn(json.dumps(albedo, ensure_ascii=False).encode("utf-8"), data, name)
        (published,) = json.loads(raw["assets.json"])["assets"]
        self.assertEqual(published["path"], albedo)
        (entry,) = json.loads(raw["catalog.json"])["assets"]
        self.assertEqual((entry["path"], [m["path"] for m in entry["members"]]), (location, [albedo]))

    def test_build_reports_unused_encoding_rule(self):
        rule = '[[encoding]]\nprefix = "textures/x"\nrole = "specular"\nencoding = "srgb"\nevidence = "e"\n'
        root = self.good_root(cc0("textures") + tag("textures") + rule)
        human = self.run_tool("build", root=root)
        self.assertEqual(human.returncode, 0, human.stderr)
        self.assertIn("unused encoding textures/x role specular", human.stdout.splitlines())
        machine = self.run_tool("build", "--json", root=root)
        self.assertEqual(json.loads(machine.stdout)["unused_encodings"],
                         [{"prefix": "textures/x", "role": "specular"}])

    def test_root_level_file_needs_kind(self):
        root = self.tree({"pack.zip": b"z", "sources.toml": b""})
        result = self.run_tool("build", "--json", root=root)
        self.assertEqual(result.returncode, 1)
        error = json.loads(result.stderr)["error"]
        self.assertEqual(error["kind"], "sources_invalid")
        self.assertIn("top-level entry 'pack.zip'", error["detail"])
        self.assertIn("[[kind]]", error["detail"])

    def test_root_missing(self):
        result = self.run_tool("--json", "build", root=Path("/nonexistent/asset-tree"))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stderr)["error"]["kind"], "root_missing")

    def test_env_root_used(self):
        root = self.good_root()
        result = self.run_tool("build", env_root=root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((root / "assets.json").exists())
        other = self.good_root()
        self.assertEqual(self.run_tool("build", "--root", str(other), env_root=root).returncode, 0)
        self.assertTrue((other / "assets.json").exists())

    def test_json_error_shape(self):
        root = self.tree(GOOD_TREE)
        result = self.run_tool("check", "--json", root=root)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        error = json.loads(result.stderr)
        self.assertEqual(set(error), {"error"})
        self.assertEqual(set(error["error"]), {"kind", "detail"})

    def test_help_exits_zero(self):
        for args in (["--help"], ["-h"], ["help"], ["help", "build"], ["build", "--help"], ["help", "check"]):
            result = self.run_tool(*args)
            self.assertEqual(result.returncode, 0, args)
            self.assertIn("usage:", result.stdout)
            self.assertEqual(result.stderr, "")
        self.assertIn("ASSET_CATALOG_ROOT", self.run_tool("--help").stdout)
        bare = self.run_tool()
        self.assertEqual(bare.returncode, 2)
        self.assertIn("usage:", bare.stderr)


if __name__ == "__main__":
    unittest.main()
