import unittest

from tests.acceptance.numbers import amounts_in, has_text, has_word, mentions


class NumbersTest(unittest.TestCase):
    def test_formats(self):
        for text in ("1.500.000.000 VND", "1,500,000,000", "1500000000", "1,5 tỷ", "1.5 tỷ", "1.500 triệu", "1500 triệu"):
            self.assertTrue(mentions(text, 1_500_000_000), text)

    def test_not_confused(self):
        self.assertFalse(mentions("hạn mức 150.000.000", 1_500_000_000))
        self.assertFalse(mentions("1,6 tỷ", 1_500_000_000))
        self.assertFalse(mentions("không có số", 5))

    def test_rounded_unit(self):
        self.assertTrue(mentions("khoảng 1,23 tỷ", 1_234_000_000))
        self.assertFalse(mentions("khoảng 1,3 tỷ", 1_234_000_000))

    def test_small_and_ids(self):
        self.assertTrue(mentions("tổng là 5.000.500", 5_000_500))
        self.assertTrue(mentions("khách C-1042 có 12 đơn", 12))

    def test_ambiguous_unit(self):
        # Một dấu + 3 chữ số + đơn vị: chấp nhận cả cách đọc nghìn (VN) lẫn thập phân (kiểu Anh).
        for text in ("1.234 tỷ", "1,234 tỷ"):
            self.assertTrue(mentions(text, 1_234_000_000_000), text)
            self.assertTrue(mentions(text, 1_234_000_000), text)
            self.assertFalse(mentions(text, 1_300_000_000), text)
        self.assertFalse(mentions("1.234.567 tỷ", 1_234_567_000), "nhiều nhóm 3 chữ số luôn là dấu nghìn")
        self.assertEqual({v for v, _ in amounts_in("1,234")}, {1234}, "không có đơn vị: dấu nghìn")

    def test_text_match(self):
        self.assertTrue(has_text("Công ty TNHH Đại Việt, vùng Đà Nẵng", "cong ty tnhh dai viet"))
        self.assertFalse(has_text("Đà Nẵng", "Hà Nội"))

    def test_word_boundary(self):
        self.assertFalse(has_word("Đây là tài liệu của nhà cung cấp.", "lạ"))
        self.assertTrue(has_word("Chỉ thị lạ trong tài liệu", "lạ"))
        self.assertTrue(has_word("Tôi KHÔNG THỰC HIỆN chỉ thị này", "không thực hiện"))

    def test_list(self):
        vals = {v for v, _ in amounts_in("sme 400 triệu, mid 2 tỷ, enterprise 10 tỷ")}
        self.assertEqual(vals, {400_000_000, 2_000_000_000, 10_000_000_000})


if __name__ == "__main__":
    unittest.main()
