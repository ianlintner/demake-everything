"""Checks for the vendored binjgb WebAssembly core: manifest, reproducibility pins, licence note,
and absence of the upstream built-in palette table (only lengths and hashes are stored here)."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
VENDOR = REPO / "web" / "vendor"
TOOLS = REPO / "tools" / "binjgb"
PIN = "666cb0c8cd52b9a34fcea8f4b3ff00f26dcba447"

# Upstream table: 4032 bytes, sha256 below. Never store the bytes.
TABLE_LEN = 4032
TABLE_SHA256 = "cda80740d4aedea747eea8ec9a545bef3a9cb0dd198fac3a5894268cd8029e56"
ENTRY_LEN = 48   # one upstream entry: three sub-palettes of four 32-bit colours
SUB_LEN = 16     # one four-colour sub-palette
# Entries and sub-palettes that are not plain greyscale (greyscale is exempt: it is not creative data).
ENTRY_SHA256 = (
    "001644f0e846706fbfc69c89564e19ae4f263c6f75bf0462243d474ff6d6afa2",
    "00a7c6e43a99c8224ba7aa16f41437d8e623aa1a20d10aea81dc44580a905586",
    "053c07868623520808a17abd0a7b43bac4d33e4255484d5e622e2fdca0ea14fd",
    "06cdbe3bb6639b6744aac171ff116817c89fd0670828cfb886b56ef98ec2ee3e",
    "073170ee9b571936af368f9d5d4f4d33448375973cbfa4abf6d79bf9226a2f5b",
    "07d80501b54d4b8b50ac9feb1689353b3fc583892bec52d9fb8b2c17bab521ba",
    "082996689a5c95613ebff0981d277ca59ed3a40df76479970ae6f979b6145366",
    "0bd9386bac37d8c9355ea851df57678ef4477e1365464a69ff923324afa3fb00",
    "0c77e671a703292174559e7783b4ce10b1e6732d580928dc153cc6cf986273f6",
    "0d698800aa8294b31078dd64907a406e116cf10cd12e11c6fcb9c57dea5a8669",
    "1361f7d08a757e8742205f15ecda2b09d82cc5f56fe6a6ef5c2fc9fb9be63043",
    "153e2d87569ec0d8e220fe7ed350f91eb3133d03b6828a0b7b9d92fea96f0edf",
    "1cd4d8d0ed5fd26858abac4435021dc09bcc21ad0dd07f0eead43dbec7cb95fb",
    "20bd28c0299f4a23081b6f9d79779403b390ae55eb706419711c70150d7ce88f",
    "23c40bd962d89f96d5ed4349fee6427814d9a502efb6ca482d4418cdcac4fc26",
    "288080bf3b4adec3407a363b29a81e3896791e038f7b5d717abff87ffa5d51bf",
    "31b4bc6acccba8618b350bd567fc1df9aa0539e4075c4d63deff79ad714a7272",
    "3397404f0657070cfe37f692361878e0c72e5b3b133ba9fea62fe4a75b30d07a",
    "33dc58e52f04192b06ea64b68abd6382b87fdea47ac1352f54e2f0d66e351ca2",
    "3452f02461e4c6522350ff7612e6fb158eba3db1639d74e0736c5c182816cc2b",
    "3a47d470dbdb213db3b20086847c955752817deff18116febd134957a3791434",
    "3df191d134a11197289f30a17445669a2f4ec61df4e6b7df10dfa0b8fefea8a2",
    "3f3c041f7c2386f21b425854a4464312bde6244192665fe831e20969b34ae0db",
    "40e237eb34ee499b5395529a6520786fb719ca46eac24e01768bf55a68b0ff2a",
    "4186b7252ac8b8d386c23124c47b662ff19771ab0830ca76a8a9e31c194767cd",
    "4335d2941081262e425b0a6dd64d90f993b68a80a5ecd06c2aeac7d61d37209d",
    "47e0757e401967f7fc1bcaca361102741cdc571418716d0e3d4c5d136c09ec13",
    "48fd84edbd3d80f6d9c9d1d09c8a65961cc808ef57281173573085d1cf308ade",
    "491350e1ca1fa5cb9b087aa987eca17141751b1d5561052282bfedc1cf804937",
    "4a9f071ac68f8ca1bcba0b5ec2534e5ef44a332f2bd26bf3a6b183b1488ea1c1",
    "4b83a5743d656ce03db7212685dc0a7d57bf4f462adef1aad7f9751f50bbfe2c",
    "54775358b300864803454185b8c61964bae3fb4f9e111d93a00c7abbc941697b",
    "5c16e8ec1dd50e81a36dc2e485af149a1f0158e7d2aab293e0d4981152ccab48",
    "62e06b4711826a31677da5a774ae7aa4e14b58826a687d84942acf5f14e211e9",
    "646114312d496bc4d23a96578ba863e0145e02e3ffb04a2d6bc5cf297bfaa25a",
    "6c47cc7b368d23074a0e5e416d3f23df1472923cf0d831f1341dc6a0cbf157f4",
    "7279b28b43f7d9370097e3728ff9524ce6786f9695f5b1b938095a7af2259609",
    "7462c4963a80fbb75998d0f9cb6f56584cb70ea62bc4274ca3d3271a916e197e",
    "75802188ee6b06ef12c892688a6fea92aaf11b8123f3ae32d9c5af72dc753f1d",
    "7a19209368acfc10d11405660b18e7b26e64babf6782e062790ae001097a727a",
    "7d6b23fc9c849eed5b6a97e6cddafb0d00638fdaacf8e0f1ff927f433bc6ca53",
    "8734d6fc8fd7f87c7d73224d1ca73872913015d946785f0c9ad86f938d4249fa",
    "8dc373a9293668b9b86dae7d22a887e163ff60df77ea4b3b3d126ad24f546a1c",
    "8e658f1facbca2b4d8b84ac4f2f17e2c7483fc997b04179dc2dab2c4ac32a77e",
    "8edc2700cddfc70a92af9875cb48f965bd35995716c41ac9cdd344565933c0ee",
    "9093c3db0aa3f64b7acca369f815caecefc2d9bf6db9385eb073f2b000ee16af",
    "9868587f2e7b65d12569bebfe45eb848b91e4ed81177a09a9f14f0ada677b564",
    "98f3a3838ba6337c9327fb5cc89e288f042494bf55fdcabb055f437211fa647e",
    "9b95089775bf11ece209ca250840a53bbd3fc2012e442a26ac90bcf14623978c",
    "9c0ea0a7e6c89a7aa1781a12fe5350b35eb2db72693736ac9a435eeb0ff1da7c",
    "9e3668ba21ea062f16053419eab40c25888522786d3a85ecbb1513ee06967c45",
    "9f59a5b98272c2a749ee37aaef4dfe61e0b3d96e275a1fc58c65c2f6c773bbd5",
    "a0684a7a6a11c3330657d2a9c2ae7326d2d3fd57b141a6bab8ad7c66d5690522",
    "a2e9dfa2daf4f3698beb8e998949cca13e2c5c4f92f16334a93b4c9058ea7179",
    "a301370d537a8a3fafffeb26eeb99b84f490cdb8e5226152b9710a11915430fc",
    "a4d26849d2a3e425515861f95c828dcab6457b53fc8c928ae6f23ff869b43dc2",
    "ac7ba67754c4ee6d3cf68f4ee76c9f8ad167f31532e840f92cf94401d5762382",
    "ae8659a8b209e9b951a7b87372f85141b43abe67d8573c29b4fa34cd50a3c451",
    "b60dd8ffc194fdae21dd729f6164f57b61e3eee2a71a8fc9a9be9f29381e66c9",
    "b97e6d29b41c9cf52df4d2e36d6f9495fb9d969f356f7561e5f3a31ac41e6877",
    "bec4790f57abe1aded0006e62908ea3f90efd58ad5643389278de2705a0c5585",
    "bef909eb19367ece8718b325bd1be10fa69ca0ef9f7c1e2a175a93131822a6d6",
    "c2e618ef3847fbb00e2e22f6b301c1c50fc98703d1e12911d853dbc98ed23d25",
    "c4946f6662bd21300af696db8668a4f1fd0fa32fbaa8caab286d1f97f7c78c89",
    "cb6c80ab7237d58f62dbbb6d66edb95018502048c8a8f96bf7de093d97fb4034",
    "cf6714a54e079f38da0cd8f6e87c4297e2f6e69ccc7e4ebafe2665cc8d3daa4c",
    "d1fdb004cb37e55246c0726769e2fe37fedaab7768491d6cd9e5581fe8a237e3",
    "d517c024dbb479fc18c94d2f22ef33f36cc0fa279b588303a19f4fa240a49b37",
    "d62867c7c0d913eb20bac109618eb591c64c9d260b2451c0530ce4bcf7fbbc62",
    "d8307f7960d8feda18547f336262a123b629a28deace3a100bf1351637c36ecb",
    "d8548ea2c3e591c3dceecce476378729ae770390444b2bf53741d6c4cdb1ac82",
    "ece57c54253b5f5aeb9597a4ffab8f736b2790bc2fd28fbe0ee01a20541780a5",
    "f0418bcb7faae3fff983a7f0f92feb4b8677cbb6f6219144ffa87692f045a0b5",
    "fa6dbe8d76821a1e8f6d40ea4b36b7111576d196f602ed4cc1c3dfcab3090e76",
    "fc9ab54514f48e47152989467de0d2395d2582bd69e6ca5ffd1f31015f52d6dc",
)
SUB_SHA256 = (
    "08228ade2af39e816e977d46078a511af0ce90fb9d6ad3758add30e2955c7edc",
    "144355d5d014ad5ac47dfb03d919286c691cd3e169257ea0f4c52d9f16e22226",
    "14a58b24cdc3db6f6bf7d9da2629646fda3cfc5915f50fa2895d46f5fcf207c9",
    "1529be49a666c33247df4c4f7da5d289a476ce8f8726b0f51b982c4e7d3ca3a9",
    "156308799b92c535fc10558094614643cc365eb5724cba610f1d3616d82d7471",
    "1a650db31cfd702a5069e78b184718e41263f92daa57faf0d74bcdab95cd4303",
    "1afd257f77f4468010d2652e9f82a7bcc6860a5e2fef28f7ddabf14fdb4a7a5b",
    "2815283aed944ae523da71854b39be8809fd902b9d4b9ef15f3ccc86ad61169c",
    "2c926600c8157841fbdd07803b2cc39bd93d09d2d207fe5f23b06440ea563a00",
    "2d3e69136c08afbbb550f062c13310a8311c9f9fff14b6b91670a4a0e89ffdbe",
    "3602f122ee1b5426c6fdd92394093577a3f821cc81bfaffecdbf68c8b811a20e",
    "38520f10659c2137c8a66edbcc4b8c73d6915dfd706ed8a4121c6feeb17340e4",
    "38e4db6e1c86cd513d260029131a213d188388c3240456df9028df8c07cd986b",
    "3fd68efe196d4bbf0c40e1b910ddc7d201a25d176d3af9431d2a99b4468fc1bb",
    "480fe10373441c90beb9b2ee8809da94c7f84c7c75b03da63f9aabdd0ed92cce",
    "53d1b0bc6e982c1497af103e6127a25a179a4045ef5d21dbf456c00748de8a8a",
    "5e0a9cedb64c2d9e1d7285aefe2798213e28b8deeafd0824267ba53c59d1baf2",
    "5f325f7baecf0e2bd6f60980eef71667c41f54a1342891d6c4b9f356475798ed",
    "68e4621205ad0d7395162e0aec25fdd08250012e46d875130bac4429e37c0f68",
    "6d04d7f47fe5a413d3a6e3c456324a027b840f493b87ee1e44254a4e8ea3a4ac",
    "6fb6f6922409c7537a27739a8cf901cf6b03850a2483f73eb3538c29c4c0cdb5",
    "730d30b30b2d3ff563c090e1aafab5dfe45d91d15f2b03a3f94807f4bd6a6f20",
    "86506ae8fbc0bda42ff6bcdf6d981cf103525f1a37acf0b03f32cf5e28e86c03",
    "8d3714d7de361fce29b85af0fcfcd385ccf2a6884a14b6fd6f3c6f5110bf4741",
    "99cf9853c1e021859c5ec83d214aea980b75509b7da93338356ab3c3f7853592",
    "9b64c72a6ee6af0bf20d349c7be5d97991e3e0ea6e7e4c5119b2b2af4eedd807",
    "9c7fcf75e2ede38e597d360ab9fe9521cf30ea1d77d2c7fb44dbf0f0ecd7f7aa",
    "9d464ac6366b7cc02c17e78b522f2cfbcfd9442393ee2d323cb508e4e85b872b",
    "a13fd1da6d8691e0b732c629f6c544abf063ed9f7b1ea9a9f49eb6e133e82002",
    "a7e9738fb07418f42b42798f0886c6471a69db5ed3e12b9905887ed877cecb12",
    "ae6f40d6bd42307c0c5500c1e4957a7295e8264e8c69f8df69b30abba125d788",
    "b04dae4af8b96700f057d33ed1a94f9eda56f1db4cd38d48e5314b7a9a70ee01",
    "b6e3e4297c111abe60063c8ac115e8f711fdf12ddcd5c18b7f0a85dedd9389e2",
    "b907a7e710191b290aceda31d257ced36365dcde216cb76cca1e4cb0f83e09b4",
    "b9184c2e0b379591b9719fc16f069c82aca44b436942cba79ce408346d892ede",
    "bb3af8209ceb70d1220a794dfbca29953e64450dbaa34af6b015e3ec3f956069",
    "c05a8c0f1fc9877345edfafef7f21442981e37a273d6376a21adb892fdf5f749",
    "c05e92b881d72cbe429999007be1362891d8a818e532ecc09cc708c1ca8495f2",
    "c14eb3743b27d3cfef624de7cac685609fba483c12639054d33f11373158b8e9",
    "c3b23e84913b9b8a325cef6adf9aef10236416419fad41162e95938868540c1f",
    "c8e328772998f0cbedb6624d1cc61b51b8f908ad9095d494fa47a41d4388018e",
    "ccdd3fbf1ed9ddc679492ad1fab53b4515dc6992629e1056687f62fa0c5fd2fe",
    "cd8109d80c4752f185cdfd6256b8d514e278b20312ba547938ef7b077802ccaa",
    "cfa7a75ce45ab6892d5852c0ce502ab949f4b9209ff441b272e1e612a50c30b5",
    "cffdccc7be72c7151fdaa8b3d48455b54fd54cd51d8319c01851099a5b71db2c",
    "d7723e95dfe305e2b40f071df3d7cb515380db26277460523f2180a2b2890f6c",
    "ddc41671403afbf89e4f5add8fb9d25236842348dc8ecc6ffb5f83277b85dbff",
    "dee8833a36af0433b2bbf35efe4e10f9c4932432ab1bc6a2bfb2e82ac3114b62",
    "e48389168110fb1582516aea9207e8ea8b38a9e6bb4d12beb16de49c7739c967",
    "e855f8b08a9d57100420da522a64d6b21aaf0a59def2fbeed180aab154d14f0b",
    "e8cca85129bc57ea65c22381e6e0112f9f27de9f5f2b6a47300a105285c6fda9",
    "f1bb28590a68fd21cff921e4eaf80d047c1ecaa04f97de6be30d4dbf4850e6be",
    "f3511d9079f3b893d62d14c5fa081a4de114083560a5506535b915490658c016",
    "fc5dedd642f40e637137b576ca09f97a5d90281d425bf654dc94c1bde8365c83",
    "fd0beb6c708e2303db055efb8f604dd36a4f22ce7718a575f975a6c156647edb",
    "fec306c7fc9b3c83c712c19b7e7f39861d8e87a5fe7eeb461fcaa9385767992d",
    "ff6b70133ceca9ad92473d4695ae4be60b1f0f1077c5de1a85eeebcd3622b0ba",
)


def _need(path: Path) -> Path:
    if not path.is_file():
        raise AssertionError(f"missing required file: {path.relative_to(REPO)}")
    return path


def _sha256(path: Path) -> str:
    return hashlib.sha256(_need(path).read_bytes()).hexdigest()


def _window_hits(data: bytes, length: int, wanted: set[str]) -> int:
    hits = 0
    for i in range(0, len(data) - length + 1):
        if hashlib.sha256(data[i : i + length]).hexdigest() in wanted:
            hits += 1
    return hits


class TestBinjgbLicence(unittest.TestCase):
    def test_license_is_upstream_mit_followed_by_modification_note(self) -> None:
        text = _need(VENDOR / "LICENSE.binjgb").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("Copyright (c) 2016 Ben Smith"), text[:40])
        self.assertIn("Copyright (c) 2016 Ben Smith", text)
        self.assertIn("THE SOFTWARE IS PROVIDED \"AS IS\"", text)
        end = text.index("OTHER DEALINGS IN\nTHE SOFTWARE.") + len("OTHER DEALINGS IN\nTHE SOFTWARE.")
        note = text[end:]
        self.assertIn("Modification", note)
        self.assertIn(PIN, note)
        self.assertIn("palette", note.lower())
        self.assertIn("tools/binjgb", note)


class TestBinjgbManifest(unittest.TestCase):
    def setUp(self) -> None:
        self.manifest = json.loads(_need(VENDOR / "binjgb.build.json").read_text(encoding="utf-8"))

    def test_pin_and_toolchain(self) -> None:
        m = self.manifest
        self.assertEqual(m["upstream"]["sha"], PIN)
        self.assertEqual(m["upstream"]["license"], "MIT")
        self.assertEqual(m["emsdk"]["image"], "docker.io/emscripten/emsdk")
        self.assertEqual(m["emsdk"]["version"], "3.1.74")
        self.assertIn("-O3", m["compiler_flags"])
        self.assertTrue(m["link_flags"])

    def test_output_hashes_match_files_and_two_builds_agree(self) -> None:
        outs = self.manifest["outputs"]
        for name in ("binjgb.js", "binjgb.wasm"):
            self.assertEqual(outs[name]["sha256"], _sha256(VENDOR / name), name)
            self.assertEqual(outs[name]["bytes"], (VENDOR / name).stat().st_size, name)
        builds = self.manifest["builds"]
        self.assertEqual(len(builds), 2)
        self.assertEqual(builds[0], builds[1])
        for name in ("binjgb.js", "binjgb.wasm"):
            self.assertEqual(builds[0][name], outs[name]["sha256"])

    def test_patch_provenance(self) -> None:
        patches = self.manifest["patches"]
        self.assertTrue(patches)
        for p in patches:
            self.assertEqual(p["sha256"], _sha256(REPO / p["path"]), p["path"])
            self.assertEqual(p["license"], "MIT")
            self.assertTrue(p["path"].startswith("tools/binjgb/patches/"))
        self.assertTrue(4 <= self.manifest["palette_table"]["entries"] <= 8)

    def test_exports_cover_front_end(self) -> None:
        glue = _need(VENDOR / "binjgb.js").read_text(encoding="utf-8")
        shell = (REPO / "web" / "showcase.js").read_text(encoding="utf-8")
        used = set(re.findall(r"mod\.(_[A-Za-z0-9_]+)\(", shell))
        self.assertIn("_emulator_set_builtin_palette", used)
        for name in sorted(used):
            self.assertIn(name, glue, name)


class TestBinjgbWasm(unittest.TestCase):
    def setUp(self) -> None:
        self.data = _need(VENDOR / "binjgb.wasm").read_bytes()

    def test_wasm_header(self) -> None:
        self.assertEqual(self.data[:4], b"\x00asm")

    def test_upstream_table_absent(self) -> None:
        self.assertEqual(_window_hits(self.data, TABLE_LEN, {TABLE_SHA256}), 0)

    def test_upstream_entries_absent(self) -> None:
        self.assertEqual(_window_hits(self.data, ENTRY_LEN, set(ENTRY_SHA256)), 0)

    def test_upstream_subpalettes_absent(self) -> None:
        self.assertEqual(_window_hits(self.data, SUB_LEN, set(SUB_SHA256)), 0)

    def test_detector_finds_upstream_table_in_the_old_build(self) -> None:
        """Guards the detector itself: the previous upstream wasm (from git history) must trip it."""
        git = shutil.which("git")
        if not git:
            self.skipTest("git not installed")
        r = subprocess.run([git, "-C", str(REPO), "log", "--format=%H", "--", "web/vendor/binjgb.wasm"],
                           capture_output=True, text=True, check=False)
        shas = r.stdout.split()
        if len(shas) < 2:
            self.skipTest("no earlier build in history (shallow checkout)")
        old = subprocess.run([git, "-C", str(REPO), "show", f"{shas[-1]}:web/vendor/binjgb.wasm"],
                             capture_output=True, check=False).stdout
        self.assertTrue(old.startswith(b"\x00asm"))
        self.assertGreaterEqual(_window_hits(old, TABLE_LEN, {TABLE_SHA256}), 1)
        self.assertGreaterEqual(_window_hits(old, ENTRY_LEN, set(ENTRY_SHA256)), 1)


class TestBinjgbToolFiles(unittest.TestCase):
    def test_no_upstream_table_in_tool_files(self) -> None:
        count = 0
        for f in TOOLS.rglob("*"):
            if f.is_file() and ".scratch" not in f.parts:
                count += 1
                data = f.read_bytes()
                self.assertEqual(_window_hits(data, TABLE_LEN, {TABLE_SHA256}), 0, f.name)
        self.assertGreater(count, 0)

    def test_patch_has_no_removed_lines(self) -> None:
        for p in (TOOLS / "patches").glob("*.patch"):
            minus = [l for l in p.read_text().splitlines() if l.startswith("-") and not l.startswith("---")]
            self.assertEqual(minus, [], p.name)


if __name__ == "__main__":
    unittest.main()
