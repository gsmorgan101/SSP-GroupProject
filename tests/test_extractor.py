import tempfile
import unittest
from pathlib import Path
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
from ssp_project.extractor import (validate_documents, build_zero_shot_prompt,
    build_few_shot_prompt, build_chain_of_thought_prompt)


def make_pdf(path, text=True, encrypted=False):
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=300)
    if text:
        font = DictionaryObject({NameObject('/Type'): NameObject('/Font'),
            NameObject('/Subtype'): NameObject('/Type1'), NameObject('/BaseFont'): NameObject('/Helvetica')})
        page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'):
            DictionaryObject({NameObject('/F1'): writer._add_object(font)})})
        stream = DecodedStreamObject()
        stream.set_data(b'BT /F1 12 Tf 20 200 Td (Containers must use a non-root user.) Tj ET')
        page[NameObject('/Contents')] = writer._add_object(stream)
    if encrypted:
        writer.encrypt('test-password')
    writer.write(path)


class ExtractorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.pdf = self.root / 'valid.pdf'
        make_pdf(self.pdf)

    def test_validate_two_documents(self):
        other = self.root / 'other.pdf'
        make_pdf(other)
        first, second = validate_documents(self.pdf, other)
        self.assertIn('non-root user', first.text)
        self.assertEqual(len(second.pages), 1)

    def test_identical_inputs_allowed(self):
        first, second = validate_documents(self.pdf, self.pdf)
        self.assertEqual(first, second)

    def test_missing_file(self):
        with self.assertRaisesRegex(ValueError, 'does not exist'):
            validate_documents(self.pdf, self.root / 'missing.pdf')

    def test_wrong_extension(self):
        with self.assertRaisesRegex(ValueError, '.pdf'):
            validate_documents(self.pdf, self.root / 'bad.txt')

    def test_fake_pdf(self):
        bad = self.root / 'fake.pdf'
        bad.write_text('not a PDF')
        with self.assertRaisesRegex(ValueError, 'header'):
            validate_documents(self.pdf, bad)

    def test_broken_pdf(self):
        bad = self.root / 'broken.pdf'
        bad.write_bytes(b'%PDF-1.7\ninvalid')
        with self.assertRaises(ValueError):
            validate_documents(self.pdf, bad)

    def test_size_limit(self):
        with self.assertRaisesRegex(ValueError, 'at most'):
            validate_documents(self.pdf, self.pdf, max_bytes=1)

    def test_empty_file(self):
        empty = self.root / 'empty.pdf'
        empty.touch()
        with self.assertRaisesRegex(ValueError, 'nonempty'):
            validate_documents(self.pdf, empty)

    def test_encrypted_pdf(self):
        locked = self.root / 'locked.pdf'
        make_pdf(locked, encrypted=True)
        with self.assertRaisesRegex(ValueError, 'Encrypted'):
            validate_documents(self.pdf, locked)

    def test_no_text(self):
        blank = self.root / 'blank.pdf'
        make_pdf(blank, text=False)
        with self.assertRaisesRegex(ValueError, 'no extractable text'):
            validate_documents(self.pdf, blank)

    def test_zero_shot(self):
        prompt = build_zero_shot_prompt('Require non-root users.')
        self.assertIn('Require non-root users.', prompt)
        self.assertNotIn('Example 1', prompt)
        self.assertIn('requirements', prompt)

    def test_few_shot(self):
        prompt = build_few_shot_prompt('Require non-root users.')
        self.assertIn('Example 1 output:', prompt)
        self.assertIn('Example 2 output:', prompt)
        self.assertTrue(prompt.endswith('"Require non-root users."'))

    def test_chain_of_thought(self):
        prompt = build_chain_of_thought_prompt('Require non-root users.')
        self.assertIn('verify every entry', prompt)
        self.assertIn('do not include reasoning', prompt)

    def test_empty_prompt_inputs(self):
        for builder in (build_zero_shot_prompt, build_few_shot_prompt, build_chain_of_thought_prompt):
            with self.subTest(builder=builder.__name__):
                with self.assertRaises(ValueError):
                    builder('   ')
