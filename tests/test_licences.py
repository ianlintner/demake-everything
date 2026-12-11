"""Offline structural checks; upstream grant review is manual."""
from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / 'web/vendor'


class LicenceAudit(unittest.TestCase):
    def setUp(self):
        self.rows = yaml.safe_load((ROOT / 'docs/licences.yaml').read_text())
        self.assertIsInstance(self.rows, list)
        self.assertTrue(self.rows)

    def test_records(self):
        fields = set('id kind used_by upstream licence ref evidence read_on contains verdict notes'.split())
        ids = set()
        for row in self.rows:
            with self.subTest(component=row.get('id')):
                self.assertFalse(fields - row.keys())
                self.assertNotIn(row['id'], ids)
                ids.add(row['id'])
                self.assertIn(row['kind'], {'web_core', 'toolchain', 'qa_emulator', 'os_image', 'firmware'})
                self.assertIn(row['verdict'], {'bundle', 'qa_only', 'link_out', 'byo', 'blocked', 'not_audited'})
                if row['kind'] == 'web_core' and row['verdict'] == 'bundle':
                    self.assertIn(row['licence'], {'MIT', 'BSD-2-Clause', 'BSD-3-Clause', 'Apache-2.0', 'Zlib', 'ISC'})

    def test_pinned_evidence(self):
        for row in self.rows:
            with self.subTest(component=row['id']):
                if row['verdict'] == 'not_audited':
                    continue
                self.assertTrue(all(row.values()))
                self.assertIsInstance(row['used_by'], list)
                self.assertRegex(row['upstream'], r'^https://github\.com/[\w.-]+/[\w.-]+$')
                self.assertRegex(row['ref'], r'^[0-9a-f]{40}$')
                repo, sha = row['upstream'], row['ref']
                if row['evidence'] == f'{repo}/tree/{sha}':
                    self.assertEqual(row['verdict'], 'blocked')
                    self.assertEqual(row['licence'], 'none')
                    self.assertRegex(row['notes'], r'Searched .+')
                else:
                    prefix = f'{repo}/blob/{sha}/'
                    self.assertTrue(row['evidence'].startswith(prefix))
                    if (row['id'], row['evidence'][len(prefix):]) in {
                        ('hatari', 'readme.txt'), ('cbios', 'src/main.asm'),
                        ('freedos', 'kernel/main.c'),
                    }:  # Actual grants in source headers or the manual.
                        continue
                    self.assertRegex(row['evidence'][len(prefix):],
                                     r'(?i)^(?:[\w.-]+/)*(?:licen[cs]e|copying|copyright|caldera-license|gpl)(?:\.[\w.-]+)?$')

    def test_vendor_coverage(self):
        covered = set()
        for row in self.rows:
            for name in row.get('vendor_files', []):
                path = VENDOR / name
                notice = VENDOR / row['vendor_notice']
                self.assertEqual(path.parent, notice.parent)
                self.assertEqual(notice.name, 'LICENSE.' + row['id'])
                self.assertIn('Permission is hereby granted', notice.read_text())
                self.assertIn('THE SOFTWARE IS PROVIDED', notice.read_text())
                self.assertNotIn(path, covered)
                covered.add(path)
        self.assertEqual(covered, {p for p in VENDOR.rglob('*') if p.is_file()})

    def test_catalogue_has_no_pending_verifications(self):
        roadmap = (ROOT / 'docs/ROADMAP.md').read_text()
        catalogue = roadmap.split('## Part 1:', 1)[1].split('## Part 2:', 1)[0]
        self.assertNotIn('to verify', catalogue.lower())
